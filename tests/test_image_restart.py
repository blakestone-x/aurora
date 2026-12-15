"""Upload settings survive restart, but the pixels never do."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_upload_and_restart(tmp_path):
    for dep in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dep)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()

    def session(code):
        subprocess.run([sys.executable, "-c", """
from io import BytesIO
from PIL import Image
from fastapi.testclient import TestClient
from aurora import server

assert server.SIMULATE
client = TestClient(server.app)
buf = BytesIO()
Image.new("RGB", (2, 2), "blue").save(buf, format="PNG")
def upload(data=buf.getvalue()):
    return client.post("/api/image", files={"file": ("wall.png", data)})
def state():
    return client.get("/api/state").json()
""" + code], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1"}, check=True)

    session("""
assert client.post("/api/master", json={"brightness": 0.35}).is_success
assert client.post("/api/effect/plasma").is_success
before = server.SETTINGS_PATH.read_bytes()
assert upload(b"bad").status_code == 400
assert server.SETTINGS_PATH.read_bytes() == before
assert upload().is_success
assert state()["engine"]["effect"] == "image"
""")
    session("""
assert state()["engine"]["effect"] == "wavefront", state()["engine"]
assert state()["master"]["brightness"] == 0.35
assert client.post("/api/effect/image").status_code == 409
assert upload().is_success
assert client.post("/api/params", json={"brightness": 0.4, "fps": 7}).is_success
""")
    session("""
assert state()["engine"]["effect"] == "wavefront"
assert client.post("/api/effect/image").status_code == 409
assert upload().is_success
assert state()["engine"]["params"] == {"brightness": 0.4, "fps": 7}
""")
    # Change effects before closing. Master edits on the next boot must
    # not discard the inactive panel's controls either.
    session("""
assert state()["engine"]["effect"] == "wavefront"
assert upload().is_success
assert client.post("/api/params", json={"brightness": 0.6, "fps": 9}).is_success
assert client.post("/api/effect/plasma", json={"speed": 0.8}).is_success
import json
saved = json.loads(server.SETTINGS_PATH.read_bytes())
assert set(saved) == {"effect", "params", "master", "image_params"}
assert saved["image_params"] == {"brightness": 0.6, "fps": 9}
""")
    session("""
assert state()["engine"]["effect"] == "plasma"
assert state()["engine"]["params"]["speed"] == 0.8
assert client.post("/api/effect/image").status_code == 409
assert client.post("/api/master", json={"brightness": 0.25}).is_success
""")
    session("""
assert state()["master"]["brightness"] == 0.25
assert client.post("/api/effect/image").status_code == 409
assert upload().is_success
assert state()["engine"]["params"] == {"brightness": 0.6, "fps": 9}, state()["engine"]
""")
