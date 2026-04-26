"""API payload contracts for Doza UI-facing endpoints.

Phase A / Unit A1: this module is **additive only** — it defines typed payload
models and a canonical response envelope so that subsequent units (A2 service
extraction, future React/native shells) have a stable contract surface to
program against. Existing route handlers in ``app.py`` are intentionally not
modified in this unit; they will be migrated to use these contracts during A2.

Design constraints:

* Standard library only. No Pydantic / attrs / marshmallow dependency.
* Each contract exposes a ``from_json(raw)`` classmethod that either returns
  a populated dataclass or raises :class:`ContractError`. Callers can choose
  between exception-style and (parsed, error) tuple-style via
  :func:`safe_parse`.
* Validation is intentionally permissive on optional fields (mirrors how the
  current routes accept loosely-typed JSON) but strict on required fields and
  on type mismatches that would propagate as silent bugs (e.g. a list where a
  string is expected).
* Contracts describe the **request side** of UI operations. Response shapes
  are unified through :class:`ResponseEnvelope`, which provides ``ok`` and
  ``error`` factories. Existing routes that return ad-hoc shapes are left
  alone in A1; new code should prefer the envelope.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


# ---------------------------------------------------------------------------
# Errors and envelope
# ---------------------------------------------------------------------------


class ContractError(ValueError):
    """Raised when a payload fails contract validation.

    Attributes:
        message: Human-readable error message safe to surface to the client.
        http_status: Suggested HTTP status code for route layers (default 400).
        field: Name of the offending field, if known.
    """

    def __init__(
        self,
        message: str,
        *,
        http_status: int = 400,
        field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.http_status = http_status
        self.field = field

    def to_envelope(self) -> "ResponseEnvelope":
        return ResponseEnvelope.error(self.message, field=self.field)


@dataclass(frozen=True)
class ResponseEnvelope:
    """Canonical response shape: ``{ok, data?, error?, field?}``.

    Existing legacy routes return a mix of ``{'status': ...}``, ``{'error': ...}``
    and bare data payloads. New service-backed routes should prefer this
    envelope for consistency. The envelope is intentionally tiny so it can be
    JSON-serialized with stdlib :mod:`json` and consumed by any client.
    """

    ok: bool
    data: Any = None
    error: str | None = None
    field: str | None = None

    @classmethod
    def success(cls, data: Any = None) -> "ResponseEnvelope":
        return cls(ok=True, data=data)

    @classmethod
    def error_response(
        cls,
        message: str,
        *,
        field: str | None = None,
    ) -> "ResponseEnvelope":
        return cls(ok=False, error=message, field=field)

    # Short aliases used by the rest of the codebase. Kept separate from the
    # primary names so callers can pick whichever reads better at the call
    # site.
    @classmethod
    def error(
        cls,
        message: str,
        *,
        field: str | None = None,
    ) -> "ResponseEnvelope":
        return cls.error_response(message, field=field)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok}
        if self.ok:
            # Only include ``data`` when present so the wire shape stays
            # compact for endpoints that only need to acknowledge success.
            if self.data is not None:
                out["data"] = self.data
        else:
            out["error"] = self.error or "unknown error"
            if self.field is not None:
                out["field"] = self.field
        return out


# ---------------------------------------------------------------------------
# Internal validation helpers
# ---------------------------------------------------------------------------


def _require_mapping(raw: Any, *, label: str = "payload") -> Mapping[str, Any]:
    if raw is None:
        raise ContractError(f"{label} is required")
    if not isinstance(raw, Mapping):
        raise ContractError(f"{label} must be a JSON object")
    return raw


def _require_str(
    raw: Mapping[str, Any],
    key: str,
    *,
    allow_empty: bool = False,
    strip: bool = True,
) -> str:
    if key not in raw:
        raise ContractError(f"missing required field '{key}'", field=key)
    value = raw[key]
    if not isinstance(value, str):
        raise ContractError(f"field '{key}' must be a string", field=key)
    if strip:
        value = value.strip()
    if not allow_empty and not value:
        raise ContractError(f"field '{key}' must not be empty", field=key)
    return value


def _optional_str(
    raw: Mapping[str, Any],
    key: str,
    *,
    default: str | None = None,
    strip: bool = True,
) -> str | None:
    if key not in raw or raw[key] is None:
        return default
    value = raw[key]
    if not isinstance(value, str):
        raise ContractError(f"field '{key}' must be a string when provided", field=key)
    return value.strip() if strip else value


def _optional_list(
    raw: Mapping[str, Any],
    key: str,
    *,
    item_type: type | tuple[type, ...] | None = None,
) -> list[Any]:
    if key not in raw or raw[key] is None:
        return []
    value = raw[key]
    if not isinstance(value, list):
        raise ContractError(f"field '{key}' must be a list", field=key)
    if item_type is not None:
        for i, item in enumerate(value):
            if not isinstance(item, item_type):
                raise ContractError(
                    f"field '{key}[{i}]' has wrong type",
                    field=key,
                )
    return list(value)


def _optional_mapping(
    raw: Mapping[str, Any],
    key: str,
) -> dict[str, Any]:
    if key not in raw or raw[key] is None:
        return {}
    value = raw[key]
    if not isinstance(value, Mapping):
        raise ContractError(f"field '{key}' must be a JSON object", field=key)
    return dict(value)


def _coerce_seconds(value: Any, *, field_name: str) -> float:
    """Accept number or ``HH:MM:SS`` / ``MM:SS`` / numeric string. Returns float seconds.

    Mirrors the ``_to_seconds`` helper currently inlined into multiple
    routes. Centralizing it here means A2 services and any new clients share
    one parser instead of three near-identical copies.
    """

    if isinstance(value, bool):  # bool is subclass of int — reject explicitly
        raise ContractError(
            f"field '{field_name}' must be a number or timecode string",
            field=field_name,
        )
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ContractError(
                f"field '{field_name}' must not be empty",
                field=field_name,
            )
        if ":" in text:
            parts = text.split(":")
            try:
                if len(parts) == 3:
                    return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
                if len(parts) == 2:
                    return float(parts[0]) * 60 + float(parts[1])
            except ValueError as exc:
                raise ContractError(
                    f"field '{field_name}' is not a valid timecode",
                    field=field_name,
                ) from exc
        try:
            return float(text)
        except ValueError as exc:
            raise ContractError(
                f"field '{field_name}' is not a number or timecode",
                field=field_name,
            ) from exc
    raise ContractError(
        f"field '{field_name}' must be a number or timecode string",
        field=field_name,
    )


# ---------------------------------------------------------------------------
# Chat contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChatTurn:
    """A single message in a chat history list."""

    role: str
    content: str

    @classmethod
    def from_json(cls, raw: Any, *, index: int = 0) -> "ChatTurn":
        if not isinstance(raw, Mapping):
            raise ContractError(
                f"history[{index}] must be a JSON object",
                field=f"history[{index}]",
            )
        role = raw.get("role")
        content = raw.get("content")
        if role not in ("user", "assistant", "system"):
            raise ContractError(
                f"history[{index}].role must be 'user', 'assistant', or 'system'",
                field=f"history[{index}].role",
            )
        if not isinstance(content, str):
            raise ContractError(
                f"history[{index}].content must be a string",
                field=f"history[{index}].content",
            )
        return cls(role=role, content=content)


@dataclass(frozen=True)
class ChatRequest:
    """``POST /project/<project_id>/chat`` payload."""

    message: str
    history: tuple[ChatTurn, ...] = ()
    profile_id: str | None = None

    @classmethod
    def from_json(cls, raw: Any) -> "ChatRequest":
        data = _require_mapping(raw)
        message = _require_str(data, "message")
        history_raw = _optional_list(data, "history")
        history = tuple(
            ChatTurn.from_json(item, index=i) for i, item in enumerate(history_raw)
        )
        profile_id = _optional_str(data, "profile_id")
        return cls(message=message, history=history, profile_id=profile_id)


# ---------------------------------------------------------------------------
# Labels contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LabelsRequest:
    """``POST /project/<project_id>/labels`` payload.

    The current route accepts:

    * ``color_labels``: mapping of color key (string) to label name (string).
    * ``labeled_sections``: list of arbitrary section dicts (the UI owns the
      shape of each section). We validate it is a list of objects but do not
      lock down the per-section schema in A1 — that comes in A2 once the
      service layer can normalize sections.
    """

    color_labels: dict[str, str]
    labeled_sections: list[dict[str, Any]]

    @classmethod
    def from_json(cls, raw: Any) -> "LabelsRequest":
        data = _require_mapping(raw)
        color_labels_raw = _optional_mapping(data, "color_labels")
        # Force every value in color_labels to a string for safety; the UI
        # has historically posted only strings but the contract makes this
        # explicit.
        color_labels: dict[str, str] = {}
        for k, v in color_labels_raw.items():
            if not isinstance(k, str):
                raise ContractError(
                    "color_labels keys must be strings",
                    field="color_labels",
                )
            if not isinstance(v, str):
                raise ContractError(
                    f"color_labels['{k}'] must be a string",
                    field=f"color_labels.{k}",
                )
            color_labels[k] = v

        sections_raw = _optional_list(data, "labeled_sections")
        labeled_sections: list[dict[str, Any]] = []
        for i, section in enumerate(sections_raw):
            if not isinstance(section, Mapping):
                raise ContractError(
                    f"labeled_sections[{i}] must be a JSON object",
                    field=f"labeled_sections[{i}]",
                )
            labeled_sections.append(dict(section))

        return cls(color_labels=color_labels, labeled_sections=labeled_sections)


# ---------------------------------------------------------------------------
# Story contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StoryBuildRequest:
    """``POST /project/<project_id>/story/build`` payload."""

    message: str
    profile_id: str | None = None

    @classmethod
    def from_json(cls, raw: Any) -> "StoryBuildRequest":
        data = _require_mapping(raw)
        message = _require_str(data, "message")
        profile_id = _optional_str(data, "profile_id")
        return cls(message=message, profile_id=profile_id)


@dataclass(frozen=True)
class StoryUpdateRequest:
    """``PUT /project/<project_id>/story/builds/<build_id>`` payload.

    Both fields are optional — the current route updates whichever keys are
    present and ignores the rest.
    """

    clips: list[dict[str, Any]] | None = None
    story_title: str | None = None

    @classmethod
    def from_json(cls, raw: Any) -> "StoryUpdateRequest":
        data = _require_mapping(raw)
        clips: list[dict[str, Any]] | None = None
        if "clips" in data and data["clips"] is not None:
            clips_raw = _optional_list(data, "clips")
            clips = []
            for i, clip in enumerate(clips_raw):
                if not isinstance(clip, Mapping):
                    raise ContractError(
                        f"clips[{i}] must be a JSON object",
                        field=f"clips[{i}]",
                    )
                clips.append(dict(clip))
        story_title = _optional_str(data, "story_title")
        # Reject completely empty updates so the caller learns about the
        # mistake instead of silently writing nothing.
        if clips is None and story_title is None:
            raise ContractError(
                "story update must include 'clips' or 'story_title'",
            )
        return cls(clips=clips, story_title=story_title)


@dataclass(frozen=True)
class StoryClip:
    """One clip inside a story export request."""

    start_time: float
    end_time: float
    title: str = "Clip"
    editorial_note: str = ""
    order: int | None = None

    @classmethod
    def from_json(cls, raw: Any, *, index: int = 0) -> "StoryClip":
        if not isinstance(raw, Mapping):
            raise ContractError(
                f"clips[{index}] must be a JSON object",
                field=f"clips[{index}]",
            )
        start = _coerce_seconds(
            raw.get("start_time", 0),
            field_name=f"clips[{index}].start_time",
        )
        end = _coerce_seconds(
            raw.get("end_time", 0),
            field_name=f"clips[{index}].end_time",
        )
        title = raw.get("title", "Clip")
        if not isinstance(title, str):
            raise ContractError(
                f"clips[{index}].title must be a string",
                field=f"clips[{index}].title",
            )
        note = raw.get("editorial_note", "")
        if not isinstance(note, str):
            raise ContractError(
                f"clips[{index}].editorial_note must be a string",
                field=f"clips[{index}].editorial_note",
            )
        order = raw.get("order")
        if order is not None and not isinstance(order, int):
            raise ContractError(
                f"clips[{index}].order must be an integer when provided",
                field=f"clips[{index}].order",
            )
        return cls(
            start_time=start,
            end_time=end,
            title=title,
            editorial_note=note,
            order=order,
        )


@dataclass(frozen=True)
class StoryExportRequest:
    """``POST /project/<project_id>/story/export`` payload."""

    clips: tuple[StoryClip, ...]
    story_title: str = "Story"
    framerate: float | None = None
    platform: str | None = None

    @classmethod
    def from_json(cls, raw: Any) -> "StoryExportRequest":
        data = _require_mapping(raw)
        clips_raw = _optional_list(data, "clips")
        if not clips_raw:
            raise ContractError(
                "story export requires at least one clip",
                field="clips",
            )
        clips = tuple(StoryClip.from_json(c, index=i) for i, c in enumerate(clips_raw))

        story_title = _optional_str(data, "story_title") or "Story"

        framerate: float | None = None
        if "framerate" in data and data["framerate"] is not None:
            fr = data["framerate"]
            if isinstance(fr, bool) or not isinstance(fr, (int, float)):
                raise ContractError(
                    "field 'framerate' must be a number when provided",
                    field="framerate",
                )
            framerate = float(fr)

        platform = _optional_str(data, "platform")
        return cls(
            clips=clips,
            story_title=story_title,
            framerate=framerate,
            platform=platform,
        )


# ---------------------------------------------------------------------------
# Export contracts
# ---------------------------------------------------------------------------


# Canonical export categories the UI may request.
EXPORT_TYPES: tuple[str, ...] = ("labels", "social", "story", "soundbites")


@dataclass(frozen=True)
class FCPXMLExportRequest:
    """``POST /project/<project_id>/export/fcpxml`` payload.

    Accepts both the new ``types=[...]`` shape and the legacy ``type='all'``
    string for backward compatibility (the route currently supports both).
    """

    types: frozenset[str]

    @classmethod
    def from_json(cls, raw: Any) -> "FCPXMLExportRequest":
        data = _require_mapping(raw)
        types_value = data.get("types")

        if isinstance(types_value, list) and types_value:
            requested: set[str] = set()
            for i, t in enumerate(types_value):
                if not isinstance(t, str):
                    raise ContractError(
                        f"types[{i}] must be a string",
                        field=f"types[{i}]",
                    )
                cleaned = t.strip().lower()
                if not cleaned:
                    continue
                if cleaned not in EXPORT_TYPES:
                    raise ContractError(
                        f"types[{i}] '{t}' is not a known export category",
                        field=f"types[{i}]",
                    )
                requested.add(cleaned)
            if not requested:
                raise ContractError(
                    "types list must contain at least one known category",
                    field="types",
                )
        else:
            single_raw = data.get("type", "labels")
            if not isinstance(single_raw, str):
                raise ContractError(
                    "field 'type' must be a string",
                    field="type",
                )
            single = single_raw.strip().lower()
            if single == "all":
                requested = {"labels", "social", "story", "soundbites"}
            elif single in ("selects", "clips"):
                # Legacy aliases for the labels category.
                requested = {"labels"}
            elif single in EXPORT_TYPES:
                requested = {single}
            else:
                raise ContractError(
                    f"type '{single_raw}' is not a known export category",
                    field="type",
                )

        return cls(types=frozenset(requested))


# ---------------------------------------------------------------------------
# Generic helper
# ---------------------------------------------------------------------------


def safe_parse(
    contract_cls: type,
    raw: Any,
) -> tuple[Any | None, ResponseEnvelope | None]:
    """Tuple-style adapter around ``contract_cls.from_json``.

    Returns ``(parsed, None)`` on success or ``(None, envelope)`` on failure
    where ``envelope`` is a populated :class:`ResponseEnvelope` ready to be
    serialized to JSON. Useful for route handlers that prefer not to install
    a try/except around every parse call.
    """

    try:
        return contract_cls.from_json(raw), None
    except ContractError as err:
        return None, err.to_envelope()


__all__ = [
    "ChatRequest",
    "ChatTurn",
    "ContractError",
    "EXPORT_TYPES",
    "FCPXMLExportRequest",
    "LabelsRequest",
    "ResponseEnvelope",
    "StoryBuildRequest",
    "StoryClip",
    "StoryExportRequest",
    "StoryUpdateRequest",
    "safe_parse",
]
