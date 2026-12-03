"""Uwierzytelnianie, limity HTTP i cykl życia koordynatora."""

import asyncio
import hmac
import ipaddress
import logging
import os
import re
import signal
import time
from contextlib import asynccontextmanager, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from fastapi import Request
from starlette.responses import JSONResponse

from .coordinator import Coordinator, ROLES, digest
from .coordinator_limits import CoordinatorError, CryptoAdmission, RateLimiter, Settings, reject
from .metrics import RequestMetrics

logger = logging.getLogger(__name__)

BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})")
LEGACY_V1_PATHS = frozenset({
    "/api/v1/rsa/demo/encrypt",
    "/api/v1/rsa/demo/keygen",
    "/api/v1/dh/demo/exchange",
    "/api/v1/dh/sessions",
    "/api/v1/dh/nodes",
})
LEGACY_V1_PREFIXES = ("/api/v1/dh/sessions/", "/api/v1/dh/nodes/")
RSA_TEXT_PATHS = frozenset({
    "/api/v1/rsa/demo/text/encrypt",
    "/api/v1/rsa/demo/text/decrypt",
})
PARAMETER_GENERATION_PATHS = frozenset({
    "/api/v1/rsa/demo/parameters",
    "/api/v1/dh/demo/parameters",
})


def bearer(value):
    match = BEARER.fullmatch(value or "")
    if match is None:
        raise CoordinatorError(401, "UNAUTHORIZED", "Wymagany token Bearer.",
                               {"WWW-Authenticate": "Bearer"})
    return match[1]


def legacy_api_enabled():
    value = os.environ.get("RADH_LEGACY_API_ENABLED", "true").lower()
    if value not in {"true", "false"}:
        raise ValueError("RADH_LEGACY_API_ENABLED wymaga true lub false.")
    return value == "true"


@dataclass(frozen=True)
class RoleCredentials:
    current: dict[str, bytes]
    previous: dict[str, tuple[bytes, float]]


def _read_token(filename: str) -> str:
    try:
        with Path(filename).open("rb") as stream:
            raw = stream.read(129)
        token = raw.decode("ascii").strip()
        if len(raw) > 128 or re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
            raise ValueError()
        return token
    except (OSError, UnicodeError, ValueError):
        raise ValueError("Niepoprawny plik poświadczenia roli.") from None


def _read_previous_token(filename: str, wall_clock, max_grace: int):
    try:
        with Path(filename).open("rb") as stream:
            raw = stream.read(129)
        if not raw:
            return None
        match = re.fullmatch(rb"([A-Za-z0-9_-]{43}) ([0-9]{1,12})\n?", raw)
        if match is None:
            raise ValueError()
        token = match[1].decode("ascii")
        remaining = int(match[2]) - wall_clock()
        if remaining <= 0:
            return None
        if remaining > max_grace:
            raise ValueError()
        return token, remaining
    except (OSError, UnicodeError, ValueError):
        raise ValueError("Niepoprawny plik poprzedniego poświadczenia roli.") from None


def role_credentials(*, max_grace=60, clock=time.monotonic, wall_clock=time.time):
    current = {}
    current_tokens = {}
    previous = {}
    tokens = set()
    for role in ROLES:
        filename = os.environ.get("RADH_" + role.upper() + "_TOKEN_FILE")
        if filename:
            token = _read_token(filename)
            if token in tokens:
                raise ValueError("Role wymagają różnych poświadczeń.")
            tokens.add(token)
            current_tokens[role] = token
            current[role] = digest(token)
        previous_filename = os.environ.get(
            "RADH_" + role.upper() + "_PREVIOUS_TOKEN_FILE"
        )
        if previous_filename:
            loaded = _read_previous_token(previous_filename, wall_clock, max_grace)
            if loaded is not None:
                if role not in current:
                    raise ValueError("Poprzedni token wymaga bieżącego poświadczenia roli.")
                token, remaining = loaded
                # Bezpieczny stan po przerwaniu rotacji między zapisem dwóch
                # plików: identyczny poprzedni token tej samej roli nic nie dodaje.
                if token == current_tokens.get(role):
                    continue
                if token in tokens:
                    raise ValueError("Aktywne poświadczenia ról muszą być unikalne.")
                tokens.add(token)
                previous[role] = (digest(token), clock() + remaining)
    return RoleCredentials(current, previous)


class Runtime:
    def __init__(self, settings=None, *, clock=None, wall_clock=None, role_hashes=None):
        self.settings = settings or Settings.from_env()
        self.legacy_api_enabled = legacy_api_enabled()
        clock_args = {} if clock is None else {"clock": clock}
        self.coordinator = Coordinator(self.settings, **clock_args)
        self.limiter = RateLimiter(self.settings, **clock_args)
        self.crypto = CryptoAdmission(self.settings)
        self.metrics = RequestMetrics()
        self._credential_clock = time.monotonic if clock is None else clock
        self._credential_wall_clock = time.time if wall_clock is None else wall_clock
        self._credential_lock = RLock()
        self._credentials_from_files = role_hashes is None
        self._role_credentials = (
            self._load_role_credentials()
            if self._credentials_from_files
            else RoleCredentials(dict(role_hashes), {})
        )
        self.origins = frozenset(os.environ.get(
            "RADH_ALLOWED_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
        ).split(","))

    def demo_slot(self):
        # Tryb migracji zachowuje dotychczasowe zachowanie demo v1.
        return nullcontext() if self.legacy_api_enabled else self.crypto.slot()

    def new_crypto_slot(self):
        """Losowanie parametrów i nowe operacje RSA zawsze zajmują slot kolejki."""

        return self.crypto.slot()

    @property
    def role_hashes(self):
        """Bieżące skróty wyłącznie dla zgodności diagnostyki/testów."""

        with self._credential_lock:
            return dict(self._role_credentials.current)

    def _load_role_credentials(self):
        return role_credentials(
            max_grace=self.settings.role_token_grace_seconds,
            clock=self._credential_clock,
            wall_clock=self._credential_wall_clock,
        )

    def reload_role_credentials(self):
        """Atomowo przeładuj kompletny zestaw; błąd zachowuje stary snapshot."""

        if not self._credentials_from_files:
            raise ValueError("Poświadczenia wstrzyknięte nie podlegają przeładowaniu.")
        loaded = self._load_role_credentials()
        with self._credential_lock:
            self._role_credentials = loaded

    def authenticate_role(self, token):
        candidate = digest(token)
        role = None
        with self._credential_lock:
            credentials = self._role_credentials
            now = self._credential_clock()
            for name in ROLES:
                expected = credentials.current.get(name)
                if expected is not None and hmac.compare_digest(candidate, expected):
                    role = name
                old = credentials.previous.get(name)
                if (old is not None and now < old[1]
                        and hmac.compare_digest(candidate, old[0])):
                    role = name
        if role is None:
            raise CoordinatorError(401, "UNAUTHORIZED", "Niepoprawny token roli.",
                                   {"WWW-Authenticate": "Bearer"})
        return role

    def admit(self, scope, headers):
        path = scope["path"].rstrip("/")
        cfg = self.settings
        origin = headers.get("origin")
        if origin is not None and origin not in self.origins:
            reject(403, "ORIGIN_NOT_ALLOWED")
        host = (scope.get("client") or ("unknown", 0))[0]
        try:
            host = ipaddress.ip_address(host).compressed
        except ValueError:
            host = "unknown"
        ip_hash = self.coordinator.ip_identity(host)
        state = scope.setdefault("state", {})
        state["client_ip"] = host
        if path.startswith("/internal/v1/dh/"):
            token = bearer(headers.get("authorization"))
            role = self.authenticate_role(token)
            state["node_role"] = role
            self.limiter.check("internal", role, cfg.internal_rate_per_minute, cfg.internal_rate_burst)
        elif path == "/api/v2/dh/sessions" and scope["method"] == "POST":
            self.limiter.check("create", ip_hash, cfg.create_rate_per_minute, cfg.create_rate_burst)
        elif path.startswith("/api/v2/dh/"):
            self.limiter.check("read-ip", ip_hash, cfg.read_ip_rate_per_minute, cfg.read_ip_rate_per_minute)
            if path.startswith("/api/v2/dh/sessions/"):
                token = bearer(headers.get("authorization"))
                self.limiter.check("read-token", digest(token),
                                   cfg.read_token_rate_per_minute, cfg.read_token_rate_per_minute)
        elif path in RSA_TEXT_PATHS:
            self.limiter.check(
                "rsa-text", ip_hash,
                cfg.rsa_text_rate_per_minute, cfg.rsa_text_rate_burst,
            )
        elif path in PARAMETER_GENERATION_PATHS:
            self.limiter.check(
                "parameters", ip_hash,
                cfg.parameter_rate_per_minute, cfg.parameter_rate_burst,
            )
        elif path.startswith("/api/v1/"):
            self.limiter.check("crypto", ip_hash, cfg.crypto_rate_per_minute, cfg.crypto_rate_burst)


@asynccontextmanager
async def lifespan(app):
    runtime = Runtime()
    app.state.runtime = runtime

    loop = asyncio.get_running_loop()
    hup_installed = False

    def reload_credentials():
        try:
            runtime.reload_role_credentials()
        except (OSError, ValueError):
            logger.error("Role credential reload rejected; previous snapshot remains active.")
        else:
            logger.info("Role credentials reloaded.")

    if hasattr(signal, "SIGHUP"):
        try:
            loop.add_signal_handler(signal.SIGHUP, reload_credentials)
            hup_installed = True
        except (NotImplementedError, RuntimeError):
            pass

    async def cleanup_loop():
        while True:
            await asyncio.sleep(runtime.settings.cleanup_seconds)
            await asyncio.to_thread(runtime.coordinator.cleanup)

    task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        if hup_installed:
            loop.remove_signal_handler(signal.SIGHUP)


def runtime(request: Request):
    return request.app.state.runtime


class CoordinatorMiddleware:
    """Ogranicza body przed parsowaniem, także dla chunked i bez Content-Length."""

    def __init__(self, app, app_state):
        self.app, self.app_state = app, app_state

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "").rstrip("/")
        if scope["type"] != "http" or not path.startswith(("/api/", "/internal/")):
            return await self.app(scope, receive, send)
        state = self.app_state() if callable(self.app_state) else self.app_state
        rt = state.runtime
        method = scope.get("method", "OTHER")

        def observe(status):
            rt.metrics.observe(method, path, status)
        # Tryb zgodności obejmuje historyczne demo i routery sesji/obecności v1.
        if rt.legacy_api_enabled and (path in LEGACY_V1_PATHS or path.startswith(LEGACY_V1_PREFIXES)):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope["headers"]}
        response_headers = {"Cache-Control": "no-store"}
        if path.startswith(("/api/v2/", "/internal/")):
            response_headers["X-Backend-Epoch"] = rt.coordinator.epoch
        try:
            sensitive = {b"authorization", b"idempotency-key", b"x-backend-epoch",
                         b"x-node-instance", b"origin", b"content-type"}
            seen = set()
            for key, _ in scope["headers"]:
                name = key.lower()
                if name in sensitive and name in seen:
                    reject(400, "BAD_REQUEST")
                seen.add(name)
            rt.admit(scope, headers)
            data = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(data) + len(chunk) > rt.settings.max_request_bytes:
                    reject(413, "REQUEST_TOO_LARGE")
                data.extend(chunk)
                if not message.get("more_body", False):
                    break
            if data and headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                reject(415, "UNSUPPORTED_MEDIA_TYPE")
        except CoordinatorError as error:
            observe(error.status)
            response = JSONResponse(
                {"error": {"code": error.code, "message": error.message}},
                status_code=error.status, headers={**error.headers, **response_headers},
            )
            return await response(scope, receive, send)

        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(data), "more_body": False}
            return await receive()

        start = None
        chunks = bytearray()
        oversized = False

        async def bounded_send(message):
            nonlocal start, oversized
            if message["type"] == "http.response.start":
                start = message
            elif message["type"] == "http.response.body":
                if len(chunks) + len(message.get("body", b"")) > rt.settings.max_response_bytes:
                    oversized = True
                elif not oversized:
                    chunks.extend(message.get("body", b""))

        try:
            await self.app(scope, replay, bounded_send)
        except Exception:
            logger.error("Unhandled coordinator request error")
            observe(500)
            response = JSONResponse(
                {"error": {"code": "INTERNAL_ERROR", "message": "Nieoczekiwany błąd serwera."}},
                status_code=500, headers=response_headers,
            )
            return await response(scope, receive, send)
        if oversized:
            observe(503)
            response = JSONResponse(
                {"error": {"code": "SERVICE_UNAVAILABLE", "message": "Odpowiedź przekracza limit."}},
                status_code=503, headers={**response_headers, "Retry-After": "5"},
            )
            return await response(scope, receive, send)
        if start is not None:
            observe(start["status"])
            replaced = {key.lower().encode() for key in response_headers}
            start["headers"] = [(k, v) for k, v in start["headers"] if k.lower() not in replaced]
            start["headers"].extend((k.lower().encode(), v.encode()) for k, v in response_headers.items())
            await send(start)
            await send({"type": "http.response.body", "body": bytes(chunks)})
