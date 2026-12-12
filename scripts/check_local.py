"""Portable offline checks; complements, does not replace, the Docker validator."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app.catalog import ROOT
from app.main import app


def main():
    for name in ["Dockerfile", ".env.example", "requirements.txt", "APPROACH.md"]:
        assert (ROOT / name).is_file(), f"Missing {name}"
    keys = {line.split("=", 1)[0] for line in (ROOT / ".env.example").read_text().splitlines()
            if line and not line.startswith("#") and "=" in line}
    assert keys == {"OPENAI_API_KEY", "OPENAI_BASE_URL", "PORT"}
    assert ".env" in (ROOT / ".dockerignore").read_text().splitlines()
    assert "${PORT" in (ROOT / "Dockerfile").read_text()
    tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    assert ".env" not in tracked
    with patch.dict(os.environ, {"OPENAI_API_KEY": "dummy", "OPENAI_BASE_URL": "http://127.0.0.1:9/v1"}), \
            patch("app.main.load_dotenv"), patch("app.main.prepare_index", new=offline_index):
        with TestClient(app) as client:
            assert client.get("/health").json() == {"status": "ok"}
            for body in [{}, {"messages": "hello"}, {"messages": []}]:
                assert client.post("/chat", json=body).status_code == 422
            response = client.post("/chat", json={"messages": [{"role": "user", "content": "Assess Docker"}]})
            assert response.status_code == 200
            assert set(response.json()) == {"reply", "recommendations", "end_of_conversation"}
            assert client.get("/health").status_code == 200
    print("PASS: local structure, exact env keys, health, validation, unreachable gateway, schema")
    print("Docker build/run and real-model recommendation quality are separate checks.")


async def offline_index(*args):
    return None


if __name__ == "__main__":
    main()
