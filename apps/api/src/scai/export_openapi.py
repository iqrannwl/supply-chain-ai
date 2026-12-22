"""Write the API's OpenAPI document to a file (used to generate the TypeScript client)."""

import argparse
import json
from pathlib import Path

from scai.config import ApiSettings
from scai.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    app = create_app(ApiSettings(expose_api_docs=True))
    args.output.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
