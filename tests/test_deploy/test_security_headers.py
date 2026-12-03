"""Statyczny kontrakt G14 dla nagłówków także na odpowiedziach błędów."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_security_headers_are_always_added_without_wildcard_cors():
    headers = (ROOT / "deploy/security-headers.conf").read_text()
    assert headers.count(" always;") == 4
    assert "X-Content-Type-Options" in headers
    assert "Referrer-Policy" in headers
    assert "Content-Security-Policy" in headers
    assert "frame-ancestors 'none'" in headers
    assert "unsafe-inline" not in headers and "unsafe-eval" not in headers
    assert "Access-Control-Allow-Origin *" not in headers


def test_proxy_error_routes_include_security_headers_and_no_store():
    app = (ROOT / "deploy/nginx-app.conf").read_text()
    for name in ("@forbidden", "@too_large", "@rate_limited"):
        line = next(line for line in app.splitlines() if f"location {name}" in line)
        assert "security-headers.conf" in line
        assert "Cache-Control 'no-store' always" in line
    proxy = (ROOT / "deploy/proxy-backend.conf").read_text()
    assert 'add_header Cache-Control "no-store" always;' in proxy
    assert "include /etc/nginx/security-headers.conf;" in proxy
