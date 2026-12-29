#!/usr/bin/env python3
"""Run every CI check locally before committing (see AGENTS.md).

Mirrors .github/workflows/ci.yml as far as this machine allows:
lint, backend tests, frontend tests/build/bundle, security ignores.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

AUTHOR_NAME = "Aylwin-05"
AUTHOR_EMAIL = "vivianaylwin05@gmail.com"
REQUIRED_TRIVY_IGNORES = ("CVE-2024-23342", "CVE-2026-85394")


def run(cmd: str | list[str], cwd: Path = ROOT, shell: bool = False) -> None:
    print(f"\n> {cmd if isinstance(cmd, str) else ' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, shell=shell)
    if result.returncode != 0:
        print(f"\nFAILED (exit {result.returncode}): {cmd}")
        sys.exit(result.returncode)


def check_identity() -> None:
    name = subprocess.run(
        ["git", "config", "user.name"], capture_output=True, text=True, cwd=ROOT
    ).stdout.strip()
    email = subprocess.run(
        ["git", "config", "user.email"], capture_output=True, text=True, cwd=ROOT
    ).stdout.strip()
    if name != AUTHOR_NAME or email != AUTHOR_EMAIL:
        print(
            f"git identity is '{name} <{email}>', expected "
            f"'{AUTHOR_NAME} <{AUTHOR_EMAIL}>'.\n"
            f'Fix: git config user.name "{AUTHOR_NAME}" && '
            f'git config user.email "{AUTHOR_EMAIL}"'
        )
        sys.exit(1)
    print(f"git identity ok: {name} <{email}>")


def check_trivyignore() -> None:
    path = ROOT / ".trivyignore"
    lines = {line.strip() for line in path.read_text(encoding="utf-8").splitlines()}
    missing = [cve for cve in REQUIRED_TRIVY_IGNORES if cve not in lines]
    if missing:
        print(
            ".trivyignore is missing bare CVE lines: "
            f"{', '.join(missing)} (comments do not ignore findings)"
        )
        sys.exit(1)
    print(".trivyignore ok")


def backend_python() -> str:
    for candidate in (BACKEND / ".venv/Scripts/python.exe", BACKEND / ".venv/bin/python"):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def main() -> None:
    check_identity()
    check_trivyignore()

    venv_python = backend_python()
    run([sys.executable, "-m", "ruff", "check", "."], cwd=BACKEND)
    run([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=BACKEND)
    run([venv_python, "-c", "import app.main"], cwd=BACKEND)

    heads = subprocess.run(
        [venv_python, "-m", "alembic", "heads"], capture_output=True, text=True, cwd=BACKEND
    )
    head_lines = [line for line in heads.stdout.splitlines() if line.strip()]
    if len(head_lines) != 1:
        print(f"expected exactly 1 alembic head, got {len(head_lines)}:\n{heads.stdout}")
        sys.exit(1)
    print(f"alembic heads ok: {head_lines[0]}")

    run(
        [venv_python, "-m", "pytest", "test_all.py", "-x", "-q", "-o", "faulthandler_timeout=120"],
        cwd=BACKEND,
    )

    for cmd in (
        "npx tsc --noEmit",
        "node --test all.test.js",
        "npx vitest run",
        "npm run build",
        "npm run check:bundle",
        "npm audit --omit=dev",
    ):
        run(cmd, cwd=FRONTEND, shell=True)

    print("\nAll pre-commit CI checks passed.")


if __name__ == "__main__":
    main()
