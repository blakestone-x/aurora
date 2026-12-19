"""Fresh startup should never replace an existing unreadable calibration."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("mode", ["preview", "preview-fresh", "hardware-mocked", "hardware-fresh-mocked"])
def test_layout_startup_preserves_data(tmp_path, mode):
    for dep in ("fastapi", "uvicorn", "multipart", "httpx"):
        pytest.importorskip(dep)
    shutil.copytree(Path(__file__).resolve().parents[1] / "aurora", tmp_path / "aurora")
    (tmp_path / "static").mkdir()
    path = tmp_path / "data"
    if not mode.startswith("hardware"):
        path /= "preview"
    path /= "layout.json"
    path.parent.mkdir(parents=True)
    original = b'{"units": [unfinished calibration\r\n'
    if "fresh" not in mode:
        path.write_bytes(original)
    subprocess.run([sys.executable, "-c", """
import sys
from fastapi.testclient import TestClient

mode = sys.argv[1]
if mode.startswith("hardware"):
    from aurora import bridge
    assert bridge.SIMULATE  # the SDK was never imported
    bridge.SIMULATE = False
    class UnreachableBridge:
        def __init__(self):
            raise AssertionError("Bridge must not be constructed")
    if mode == "hardware-mocked":
        bridge.Bridge = UnreachableBridge
        try:
            from aurora import server
        except RuntimeError as err:
            assert "Restore a valid layout" in str(err), err
        else:
            raise AssertionError("Startup must stop before creating the hardware bridge")
    else:
        bridge.Bridge = type("SyntheticBridge", (), {})
        from aurora import server
        assert server.layout_editable and server.LAYOUT_PATH.is_file()
        assert isinstance(server.bridge, bridge.Bridge)
else:
    from aurora import server
    assert server.SIMULATE
    env = TestClient(server.app)
    prior = env.get("/api/state").json()
    assert prior["layout_editable"] is (mode == "preview-fresh")
    response = env.post("/api/layout/unit", json={"uid": "fan-0", "rotation_deg": 35})
    if mode == "preview":
        assert response.status_code == 503, response.text
        assert server.engine.layout_save_cb is None
        assert env.get("/api/state").json()["layout"] == prior["layout"]
    else:
        assert response.is_success, response.text
        assert server.Layout.load(server.LAYOUT_PATH).units[0].rotation_deg == 35
""", mode], cwd=tmp_path, env={**os.environ, "AURORA_SIMULATE": "1"}, check=True)
    if "fresh" in mode:
        assert path.is_file()
    else:
        assert path.read_bytes() == original
