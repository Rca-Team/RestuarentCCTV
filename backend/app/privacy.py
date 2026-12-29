"""Privacy gate for anything that leaves the box toward an LLM.

Default: structured counts, table states, events and alerts only.
Video frames, JPEG bytes, faces and raw detections are stripped unless the owner
explicitly opts in with `privacy_send_frames` (still off by default, and even then
this module never attaches image bytes — the opt-in only unlocks a future path).
"""
from __future__ import annotations

from typing import Any

BLOCKED_KEYS = {
    "frame", "frames", "jpeg", "jpg", "image", "images", "snapshot", "raw",
    "face", "faces", "embedding", "embeddings", "bbox", "xyxy", "polygon",
    "table_bbox", "last_raw", "video", "pixels", "crop",
}


def sanitize_for_llm(payload: Any, allow_frames: bool = False) -> Any:
    """Return a copy of *payload* with visual / biometric fields removed."""
    if isinstance(payload, dict):
        out = {}
        for k, v in payload.items():
            key = str(k).lower()
            if key in BLOCKED_KEYS and not (allow_frames and key in {"polygon", "bbox"}):
                continue
            if isinstance(v, (bytes, bytearray, memoryview)):
                continue
            out[k] = sanitize_for_llm(v, allow_frames=allow_frames)
        return out
    if isinstance(payload, list):
        return [sanitize_for_llm(x, allow_frames=allow_frames) for x in payload]
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return None
    return payload


def assert_no_visuals(payload: Any) -> None:
    """Raise if a sanitized payload still looks like it carries image data."""
    blob = str(payload).lower()
    for needle in ("data:image", "/9j/", "\xff\xd8", "image/jpeg"):
        if needle in blob:
            raise ValueError("visual payload leaked into LLM context")
    if isinstance(payload, dict):
        for k, v in payload.items():
            if str(k).lower() in BLOCKED_KEYS:
                raise ValueError(f"blocked key {k!r} present in LLM context")
            assert_no_visuals(v)
    elif isinstance(payload, list):
        for x in payload:
            assert_no_visuals(x)
