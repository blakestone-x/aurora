"""Invalid preset names must not resolve to existing storage keys."""
import pytest

from aurora.presets import preset_name


@pytest.mark.parametrize("value", ["Night!", "Night/", "Night🎨", "A" * 41,
                                   ".", "..", "", "   ", None, 12])
def test_invalid_name_is_not_sanitized_into_another_key(value):
    with pytest.raises(ValueError):
        preset_name(value)


def test_preserve_valid_names_and_trim_outer_whitespace():
    assert preset_name("  Sky blue_1.2-A  ") == "Sky blue_1.2-A"
    assert preset_name("A" * 40) == "A" * 40
