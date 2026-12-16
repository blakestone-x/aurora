"""A delayed slider edit must not change another effect's shared parameter."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_param_target(tmp_path):
    for dep in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dep)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()
    subprocess.run([sys.executable, "-c", """
from fastapi.testclient import TestClient
from aurora import server

assert server.SIMULATE
slider = TestClient(server.app)
remote = TestClient(server.app)
assert slider.post("/api/effect/helix").is_success
assert remote.post("/api/effect/plasma", json={"speed": 0.65}).is_success
before = server.SETTINGS_PATH.read_bytes()
late = slider.post("/api/params?effect=helix", json={"speed": 2.25})
def speed():
    return remote.get("/api/state").json()["engine"]["params"]["speed"]
assert late.status_code == 409, (late.status_code, speed())
assert speed() == 0.65
assert server.SETTINGS_PATH.read_bytes() == before
assert slider.post("/api/params?effect=plasma", json={"speed": 1.5}).is_success
assert speed() == 1.5
assert slider.post("/api/params", json={"speed": 0.75}).is_success
assert speed() == 0.75
"""], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1"}, check=True)
