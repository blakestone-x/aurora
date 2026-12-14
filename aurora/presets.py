"""Preset names are storage keys and URL segments for apply/delete."""
import json
import re
from pathlib import Path


def preset_name(value: object) -> str:
    """Reject invalid names rather than aliasing another preset on save."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter a preset name.")
    name = value.strip()
    if len(name) > 40:
        raise ValueError("Use at most 40 characters for a preset name.")
    if name in (".", "..") or not re.fullmatch(r"[A-Za-z0-9 _.-]+", name):
        raise ValueError("Use letters A-Z, digits, spaces, _ . or - (not . or .. alone).")
    return name


class PresetReadError(Exception):
    """A stored library could not be safely loaded for a read or edit."""


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def read_presets(path: Path) -> dict:
    """Only a missing file means first run. Never rewrite a partial library."""
    try:
        presets = json.loads(path.read_bytes(), object_pairs_hook=_unique_keys)
        if not isinstance(presets, dict):
            raise ValueError("expected a preset map")
        for entry in presets.values():
            if not isinstance(entry, dict) or not isinstance(entry.get("effect"), str):
                raise ValueError("expected a preset with an effect")
            for key in ("master", "params"):
                if entry.get(key) is not None and not isinstance(entry[key], dict):
                    raise ValueError(f"expected a {key} map")
        return presets
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise PresetReadError from exc
