"""Mask every credential in a generated .env so it never appears in GitHub Actions logs.

Prints one ``::add-mask::`` workflow command per secret value, including connection URLs that
embed a password. Values are never printed in any other form.
"""

import sys
from pathlib import Path

SENSITIVE = ("PASSWORD", "SECRET", "_URL", "KEY", "SALT")


def main() -> None:
    for line in Path(sys.argv[1]).read_text().splitlines():
        if "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        if value and any(marker in key for marker in SENSITIVE):
            print(f"::add-mask::{value}")  # noqa: T201 (workflow command)


if __name__ == "__main__":
    main()
