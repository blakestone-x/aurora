"""Exercise startup in a fresh interpreter without importing the real SDK."""
import os
import subprocess
import sys
from pathlib import Path


def run_bridge(value, code):
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "AURORA_SIMULATE": value},
        capture_output=True, text=True,
    )


def test_preview_does_not_import_sdk_or_start_workers():
    result = run_bridge("1", """
import sys
from unittest.mock import patch

class RejectSDK:
    def find_spec(self, fullname, path, target=None):
        if fullname == "cuesdk":
            raise AssertionError("preview imported cuesdk")

sys.meta_path.insert(0, RejectSDK())
from aurora.bridge import Bridge

bridge = Bridge()
with patch("threading.Thread.start") as start:
    bridge.start()
    start.assert_not_called()
assert bridge.status["reason"] == "preview_only"
assert not bridge.led_ids
assert not bridge.push_frame([(1, (255, 0, 0))])
bridge.stop()
""")
    assert result.returncode == 0, result.stderr


def test_invalid_preview_flag_does_not_silently_enable_hardware():
    result = run_bridge("yes", "import aurora.bridge")
    assert result.returncode != 0
    assert "AURORA_SIMULATE must be" in result.stderr
