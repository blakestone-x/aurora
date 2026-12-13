"""Preset names are storage keys and URL segments for apply/delete."""
import re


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
