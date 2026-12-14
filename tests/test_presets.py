"""Invalid preset names must not resolve to existing storage keys."""
import pytest

from aurora.presets import PresetReadError, preset_name, read_presets


@pytest.mark.parametrize("value", ["Night!", "Night/", "Night🎨", "A" * 41,
                                   ".", "..", "", "   ", None, 12])
def test_invalid_name_is_not_sanitized_into_another_key(value):
    with pytest.raises(ValueError):
        preset_name(value)


def test_preserve_valid_names_and_trim_outer_whitespace():
    assert preset_name("  Sky blue_1.2-A  ") == "Sky blue_1.2-A"
    assert preset_name("A" * 40) == "A" * 40


@pytest.mark.parametrize("contents", [
    b'{"Night":{"effect":"plasma"}',
    b'{"Night":{"effect":"plasma"},"Night":{"effect":"off"}}',
    b'{"Night":{"effect":"plasma"},"Day":null}',
    b'{"Night":{"effect":"plasma","params":[]}}',
    b'{"Night":{"effect":"plasma","master":true}}',
    b'[]', b'null', b'', b'\xff',
])
def test_damaged_library_is_not_an_empty_library(tmp_path, contents):
    path = tmp_path / "presets.json"
    path.write_bytes(contents)
    with pytest.raises(PresetReadError):
        read_presets(path)
    assert path.read_bytes() == contents


def test_first_run_and_recovery(tmp_path):
    path = tmp_path / "presets.json"
    assert read_presets(path) == {}
    path.mkdir()
    with pytest.raises(PresetReadError):
        read_presets(path)
    path.rmdir()
    path.write_text('{"Night":{"effect":"plasma"}}')
    assert read_presets(path) == {"Night": {"effect": "plasma"}}
