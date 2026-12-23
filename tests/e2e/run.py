"""Run the Playwright specs with settings from .env (used by `make test-e2e`).

Reads only the two values the tests need: the demo users' password and the web app's base URL.
Extra arguments are passed to `playwright test` (for example `--headed` or a spec name).
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> int:
    env_file = read_env(ROOT / ".env")
    env = dict(os.environ)
    env["E2E_PASSWORD"] = env_file.get("SCAI_KEYCLOAK_DEV_USER_PASSWORD", "")
    env.setdefault(
        "E2E_BASE_URL",
        os.environ.get("SCAI_WEB_BASE_URL")
        or env_file.get("SCAI_WEB_BASE_URL")
        or "http://localhost:3000",
    )
    env["COREPACK_ENABLE_DOWNLOAD_PROMPT"] = "0"
    command = [
        "corepack",
        "pnpm",
        "--filter",
        "@scai/e2e",
        "exec",
        "playwright",
        "test",
        *sys.argv[1:],
    ]
    return subprocess.call(command, cwd=ROOT, env=env)  # noqa: S603 - fixed command, no shell


if __name__ == "__main__":
    sys.exit(main())
