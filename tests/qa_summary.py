"""Zbiorczy raport QA z plików JUnit XML (pytest): PASS/FAIL/ERROR/SKIP/XFAIL/XPASS osobno.

pytest zapisuje xfail w JUnit jako <skipped type="pytest.xfail">, a CI pokazywało go
razem z SKIP. Ten skrypt rozdziela te kategorie i dopisuje SHA, datę oraz środowisko,
żeby raport #127/#128 był powtarzalny.

Użycie:
    python tests/qa_summary.py pytest-results.xml backend-unit-results.xml e2e-results.xml
    python tests/qa_summary.py --list skip,xfail pytest-results.xml   # lista z powodami
"""

from __future__ import annotations

import argparse
import datetime as dt
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

KINDS = ("pass", "fail", "error", "skip", "xfail", "xpass")


def classify(case: ET.Element) -> tuple[str, str]:
    """Zwraca (kategoria, powód) dla jednego <testcase>."""
    for child in case:
        reason = (child.get("message") or child.text or "").strip().splitlines()[0:1]
        reason = reason[0] if reason else ""
        if child.tag == "failure":
            # xfail(strict=True), który nagle przechodzi, pytest raportuje jako failure „XPASS(strict)”.
            return ("xpass" if "XPASS" in (child.get("message") or "") else "fail"), reason
        if child.tag == "error":
            return "error", reason
        if child.tag == "skipped":
            return ("xfail" if child.get("type") == "pytest.xfail" else "skip"), reason
    return "pass", ""


def suites(path: Path):
    root = ET.parse(path).getroot()
    return [root] if root.tag == "testsuite" else list(root)


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return "nieznany"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--list", default="", help="kategorie do wypisania z powodami, np. skip,xfail,fail")
    args = parser.parse_args()
    wanted = {k for k in args.list.split(",") if k}

    print(f"**SHA:** `{git_sha()}` · **data:** {dt.datetime.now().astimezone():%Y-%m-%d %H:%M %Z} · "
          f"**środowisko:** {platform.system()} {platform.release()}, Python {platform.python_version()}\n")
    print("| Raport | PASS | FAIL | ERROR | SKIP | XFAIL | XPASS |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    details: list[str] = []
    bad = 0
    for path in args.reports:
        if not path.exists():
            print(f"| {path.name} | brak pliku: testy nie zostały uruchomione | | | | | |")
            bad += 1
            continue
        counts: Counter[str] = Counter()
        for suite in suites(path):
            for case in suite.iter("testcase"):
                kind, reason = classify(case)
                counts[kind] += 1
                if kind in wanted:
                    details.append(f"- {kind.upper()} `{case.get('classname')}::{case.get('name')}` — {reason}")
        bad += counts["fail"] + counts["error"] + counts["xpass"]
        print(f"| {path.name} | " + " | ".join(str(counts[k]) for k in KINDS) + " |")
    if details:
        print("\n" + "\n".join(details))
    print("\nSKIP i XFAIL nie są liczone jako PASS. XPASS oznacza, że oczekiwany defekt zniknął — usuń xfail.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
