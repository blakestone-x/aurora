"""The real simulator must keep layout readback and render mapping on a failed save."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_failed_swap_keeps_both_mounts_and_preview_positions(tmp_path):
    for dependency in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dependency)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()
    subprocess.run([sys.executable, "-c", """
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from aurora import server

assert server.SIMULATE
client = TestClient(server.app, raise_server_exceptions=False)
path = server.LAYOUT_PATH
original = path.read_bytes()
state_before = client.get("/api/state").json()["layout"]
positions_before = server.engine._positions.copy()
first, second = state_before["units"][:2]
change = {"uid": first["uid"], "slot": second["slot"], "swapWith": second["uid"],
          "rotation_deg": 35}
replace = Path.replace

def fail_layout(destination, target):
    if target == path:
        raise OSError("fictional disk failure")
    return replace(destination, target)

with patch.object(Path, "replace", fail_layout):
    failed = client.post("/api/layout/unit", json=change)
    assert failed.status_code >= 500, failed.text
    current = client.get("/api/state").json()["layout"]
    assert current == state_before, [(row["uid"], row["slot"], row["rotation_deg"]) for row in current["units"][:2]]
    assert path.read_bytes() == original
    assert (server.engine._positions == positions_before).all()
    assert failed.status_code == 503 and not failed.json()["ok"], failed.text
    assert "fictional disk failure" not in failed.text and str(path) not in failed.text

retried = client.post("/api/layout/unit", json=change)
assert retried.status_code == 200, retried.text
current = client.get("/api/state").json()["layout"]
assert current == json.loads(json.dumps(server.Layout.load(path).to_dict()))
assert current["units"][0]["slot"] == second["slot"] and current["units"][1]["slot"] == first["slot"]
assert current["units"][0]["rotation_deg"] == 35
assert (server.engine._positions == server.layout.all_led_positions()).all()
assert (server.engine._positions != positions_before).any()

# Both requests use the same lifespan/ASGI portal. A blocked disk commit
# should neither stall the read nor publish uncommitted simulator geometry.
staged, release = Event(), Event()
confirmed = path.read_bytes()
positions = server.engine._positions.copy()
reverse = {"uid": first["uid"], "slot": first["slot"], "swapWith": second["uid"]}

def gate_layout(destination, target):
    if target == path:
        staged.set()
        assert release.wait(8), "did not release temporary replace"
    return replace(destination, target)

with client, patch.object(Path, "replace", gate_layout), ThreadPoolExecutor(2) as tasks:
    writing = tasks.submit(client.post, "/api/layout/unit", json=reverse)
    try:
        assert staged.wait(5)
        reading = tasks.submit(client.get, "/api/state")
        assert reading.result(timeout=3).json()["layout"] == current
        assert path.read_bytes() == confirmed
        assert (server.engine._positions == positions).all()
    finally:
        release.set()
    assert writing.result(timeout=5).is_success
    after = client.get("/api/state").json()["layout"]
    assert after["units"][0]["slot"] == first["slot"] and after["units"][1]["slot"] == second["slot"]
    assert after == json.loads(json.dumps(server.Layout.load(path).to_dict()))

"""], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        check=True, timeout=20)
