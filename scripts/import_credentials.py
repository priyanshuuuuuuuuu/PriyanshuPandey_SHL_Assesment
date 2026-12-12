"""Convert the supplied local JSON into the runtime's required environment names."""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import set_key

from app.catalog import ROOT


def import_credentials(path: Path):
    values = json.loads(path.read_text(encoding="utf-8-sig"))
    key, base = values.get("api_key"), values.get("base_url")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Missing api_key")
    if not isinstance(base, str) or urlsplit(base).scheme not in {"http", "https"}:
        raise ValueError("Missing or invalid base_url")
    set_key(ROOT / ".env", "OPENAI_API_KEY", key.strip())
    set_key(ROOT / ".env", "OPENAI_BASE_URL", base.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=ROOT / "llm_api.json")
    args = parser.parse_args()
    try:
        import_credentials(args.path)
    except Exception as error:
        print(f"Could not import credentials ({type(error).__name__}). Check the JSON file and required field names.")
        raise SystemExit(1)
    print("Configured .env for the SHL gateway. No credentials displayed.")
