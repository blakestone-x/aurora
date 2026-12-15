"""A damaged settings section must not prevent startup or erase other sections."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("settings, expected_speed, expected_brightness", [
    ({"effect": "plasma", "master": [0.3], "params": {"speed": 1.2}}, 1.2, 1.0),
    ({"effect": "plasma", "master": {"brightness": 0.3}, "params": "old"}, 0.5, 0.3),
    ({"effect": "off", "master": "old", "params": [1]}, None, 1.0),
])
def test_restore_partial_settings(tmp_path, settings, expected_speed, expected_brightness):
    for dep in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dep)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()
    path = tmp_path / "data" / "preview" / "settings.json"
    path.parent.mkdir(parents=True)
    original = json.dumps(settings)
    path.write_text(original)
    result = subprocess.run([sys.executable, "-c", """
from fastapi.testclient import TestClient
from aurora import server

assert server.SIMULATE
response = TestClient(server.app).get("/api/state")
response.raise_for_status()
print(response.text)
"""], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1"},
        check=True, stdout=subprocess.PIPE, text=True)
    state = json.loads(result.stdout)
    assert state["engine"]["effect"] == settings["effect"]
    assert state["engine"]["params"].get("speed") == expected_speed
    assert state["master"]["brightness"] == expected_brightness
    assert path.read_text() == original
