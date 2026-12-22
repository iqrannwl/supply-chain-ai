"""Create a local .env from .env.example with fresh random development secrets.

Every value written as ``generate`` gets a new random secret, then ``${NAME}`` references are
expanded so docker compose, ``uv run --env-file`` and the shell all read the same final values.
Refuses to overwrite an existing file. Standard library only; run with ``python3``.
"""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

GENERATE = "generate"
REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)\}")
LINE = re.compile(r"^([A-Z0-9_]+)=(.*)$")


def render(template: str) -> str:
    values: dict[str, str] = {}
    lines = template.splitlines()
    for line in lines:
        match = LINE.match(line)
        if match:
            key, value = match.groups()
            values[key] = secrets.token_hex(24) if value == GENERATE else value

    def expand(value: str) -> str:
        def substitute(ref: re.Match[str]) -> str:
            name = ref.group(1)
            if name not in values:
                raise SystemExit(f"unknown reference ${{{name}}} in .env.example")
            return values[name]

        return REFERENCE.sub(substitute, value)

    output: list[str] = []
    for line in lines:
        match = LINE.match(line)
        output.append(f"{match.group(1)}={expand(values[match.group(1)])}" if match else line)
    return "\n".join(output) + "\n"


def main() -> None:
    source = Path(sys.argv[1] if len(sys.argv) > 1 else ".env.example")
    target = Path(sys.argv[2] if len(sys.argv) > 2 else ".env")
    if target.exists():
        raise SystemExit(f"{target} already exists; not overwriting it")
    target.write_text(render(source.read_text()))
    target.chmod(0o600)
    print(f"wrote {target} with new random local secrets")  # noqa: T201 (CLI output)


if __name__ == "__main__":
    main()
