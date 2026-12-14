"""Optional API check with the preview server isolated from user data."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_create_only_preserves_existing_look(tmp_path):
    for dep in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dep)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()
    subprocess.run([sys.executable, "-c", """
from fastapi.testclient import TestClient
from aurora import server

assert server.SIMULATE
client = TestClient(server.app)
def save(name, **options):
    return client.post("/api/presets", json={"name": name, **options})

assert save("Night", createOnly=True).status_code == 200
before = server.PRESETS_PATH.read_bytes()
server.engine.set_master(0.26, 1.3)
assert save(" Night ", createOnly=True).status_code == 409
assert server.PRESETS_PATH.read_bytes() == before
assert save("night", createOnly=True).status_code == 200
assert save("Night").status_code == 200
looks = client.get("/api/presets").json()["presets"]
assert {p["name"]: p["master"]["brightness"] for p in looks} == {"Night": 0.26, "night": 0.26}
"""], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1"}, check=True)
