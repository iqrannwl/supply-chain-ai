"""Create a local .env from .env.example with fresh random development secrets.

Every value written as ``generate`` gets a new random secret, then ``${NAME}`` references are
expanded so docker compose, ``uv run --env-file`` and the shell all read the same final values.
Refuses to overwrite an existing file. ``--add-missing`` instead appends settings that were added
to .env.example after your .env was created, leaving existing values untouched. Standard library
only; run with ``python3``.
"""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

GENERATE = "generate"
REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)\}")
LINE = re.compile(r"^([A-Z0-9_]+)=(.*)$")


def _parse(text: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in map(LINE.match, text.splitlines()) if m}


def render(template: str, existing: dict[str, str] | None = None) -> str:
    """Render the template; keys in ``existing`` keep their value and are left out of the output."""
    existing = existing or {}
    values: dict[str, str] = dict(existing)
    lines = template.splitlines()
    for line in lines:
        match = LINE.match(line)
        if match and match.group(1) not in existing:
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
        if match and match.group(1) in existing:
            continue
        if existing and not match:
            continue  # comments are only written for a fresh file
        output.append(f"{match.group(1)}={expand(values[match.group(1)])}" if match else line)
    return "\n".join(output) + "\n"


def main() -> None:
    args = sys.argv[1:]
    add_missing = "--add-missing" in args
    args = [a for a in args if a != "--add-missing"]
    source = Path(args[0] if args else ".env.example")
    target = Path(args[1] if len(args) > 1 else ".env")
    if add_missing:
        if not target.exists():
            raise SystemExit(f"{target} does not exist; run make .env first")
        existing = _parse(target.read_text())
        added = render(source.read_text(), existing).strip()
        if not added:
            print("nothing to add")  # noqa: T201
            return
        with target.open("a") as handle:
            handle.write("\n# ---- added by make env-update ----\n" + added + "\n")
        names = [line.split("=", 1)[0] for line in added.splitlines()]
        print(f"added {', '.join(names)} to {target}")  # noqa: T201
        return
    if target.exists():
        raise SystemExit(f"{target} already exists; not overwriting it")
    target.write_text(render(source.read_text()))
    target.chmod(0o600)
    print(f"wrote {target} with new random local secrets")  # noqa: T201 (CLI output)


if __name__ == "__main__":
    main()
