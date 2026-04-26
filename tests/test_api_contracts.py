"""Tests for ``doza_assist.api_contracts`` (Phase A / Unit A1).

These tests treat the contract module as the source of truth for the shape
of UI-facing request payloads. They cover:

1. Happy paths for every contract.
2. Validation errors with explicit field-level messages.
3. The :class:`ResponseEnvelope` shape and serialization.
4. The :func:`safe_parse` tuple adapter.

The contracts are not yet wired into ``app.py`` routes — that migration
happens in Unit A2. These tests therefore have no dependencies on Flask or
the rest of the project.
"""

from __future__ import annotations

import pytest

from doza_assist.api_contracts import (
    ChatRequest,
    ChatTurn,
    ContractError,
    EXPORT_TYPES,
    FCPXMLExportRequest,
    LabelsRequest,
    ResponseEnvelope,
    StoryBuildRequest,
    StoryClip,
    StoryExportRequest,
    StoryUpdateRequest,
    safe_parse,
)


# ---------------------------------------------------------------------------
# ResponseEnvelope
# ---------------------------------------------------------------------------


class TestResponseEnvelope:
    def test_success_minimal(self):
        env = ResponseEnvelope.success()
        assert env.ok is True
        assert env.to_dict() == {"ok": True}

    def test_success_with_data(self):
        env = ResponseEnvelope.success({"count": 3})
        assert env.to_dict() == {"ok": True, "data": {"count": 3}}

    def test_error_includes_message(self):
        env = ResponseEnvelope.error("bad input")
        assert env.ok is False
        assert env.to_dict() == {"ok": False, "error": "bad input"}

    def test_error_with_field(self):
        env = ResponseEnvelope.error("missing", field="message")
        assert env.to_dict() == {
            "ok": False,
            "error": "missing",
            "field": "message",
        }

    def test_alias_method(self):
        # ``error`` and ``error_response`` should be equivalent.
        a = ResponseEnvelope.error("x")
        b = ResponseEnvelope.error_response("x")
        assert a == b


# ---------------------------------------------------------------------------
# ContractError
# ---------------------------------------------------------------------------


class TestContractError:
    def test_default_status_is_400(self):
        err = ContractError("nope")
        assert err.http_status == 400
        assert err.field is None
        assert str(err) == "nope"

    def test_to_envelope_round_trip(self):
        err = ContractError("bad", field="message")
        env = err.to_envelope()
        assert env.ok is False
        assert env.error == "bad"
        assert env.field == "message"


# ---------------------------------------------------------------------------
# ChatRequest
# ---------------------------------------------------------------------------


class TestChatRequest:
    def test_minimal_payload(self):
        req = ChatRequest.from_json({"message": "hi"})
        assert req.message == "hi"
        assert req.history == ()
        assert req.profile_id is None

    def test_strips_whitespace(self):
        req = ChatRequest.from_json({"message": "  hello  "})
        assert req.message == "hello"

    def test_with_history_and_profile(self):
        req = ChatRequest.from_json(
            {
                "message": "next?",
                "history": [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                ],
                "profile_id": "doc-style",
            }
        )
        assert len(req.history) == 2
        assert req.history[0] == ChatTurn(role="user", content="hi")
        assert req.history[1].role == "assistant"
        assert req.profile_id == "doc-style"

    def test_missing_message(self):
        with pytest.raises(ContractError) as exc_info:
            ChatRequest.from_json({})
        assert exc_info.value.field == "message"
        assert "message" in exc_info.value.message

    def test_blank_message_rejected(self):
        with pytest.raises(ContractError):
            ChatRequest.from_json({"message": "   "})

    def test_non_string_message(self):
        with pytest.raises(ContractError):
            ChatRequest.from_json({"message": 42})

    def test_invalid_history_role(self):
        with pytest.raises(ContractError) as exc_info:
            ChatRequest.from_json(
                {
                    "message": "ok",
                    "history": [{"role": "robot", "content": "beep"}],
                }
            )
        assert "history[0].role" in exc_info.value.field

    def test_history_must_be_list(self):
        with pytest.raises(ContractError):
            ChatRequest.from_json({"message": "ok", "history": {"x": 1}})

    def test_payload_must_be_object(self):
        with pytest.raises(ContractError):
            ChatRequest.from_json("oops")
        with pytest.raises(ContractError):
            ChatRequest.from_json(None)


# ---------------------------------------------------------------------------
# LabelsRequest
# ---------------------------------------------------------------------------


class TestLabelsRequest:
    def test_empty_payload(self):
        req = LabelsRequest.from_json({})
        assert req.color_labels == {}
        assert req.labeled_sections == []

    def test_full_payload(self):
        req = LabelsRequest.from_json(
            {
                "color_labels": {"red": "Hook", "blue": "Beat"},
                "labeled_sections": [
                    {"start": 0.0, "end": 5.0, "color": "red"},
                    {"start": 6.0, "end": 8.0, "color": "blue"},
                ],
            }
        )
        assert req.color_labels == {"red": "Hook", "blue": "Beat"}
        assert len(req.labeled_sections) == 2
        assert req.labeled_sections[0]["start"] == 0.0

    def test_color_labels_value_must_be_string(self):
        with pytest.raises(ContractError) as exc_info:
            LabelsRequest.from_json({"color_labels": {"red": 123}})
        assert "color_labels" in exc_info.value.field

    def test_section_must_be_object(self):
        with pytest.raises(ContractError):
            LabelsRequest.from_json({"labeled_sections": ["not a dict"]})

    def test_color_labels_must_be_object(self):
        with pytest.raises(ContractError):
            LabelsRequest.from_json({"color_labels": []})


# ---------------------------------------------------------------------------
# StoryBuildRequest
# ---------------------------------------------------------------------------


class TestStoryBuildRequest:
    def test_minimal(self):
        req = StoryBuildRequest.from_json({"message": "tell the hero story"})
        assert req.message == "tell the hero story"
        assert req.profile_id is None

    def test_with_profile(self):
        req = StoryBuildRequest.from_json(
            {"message": "build", "profile_id": "doc-style"}
        )
        assert req.profile_id == "doc-style"

    def test_missing_message(self):
        with pytest.raises(ContractError):
            StoryBuildRequest.from_json({})


# ---------------------------------------------------------------------------
# StoryUpdateRequest
# ---------------------------------------------------------------------------


class TestStoryUpdateRequest:
    def test_update_clips_only(self):
        req = StoryUpdateRequest.from_json(
            {"clips": [{"start_time": 1.0, "end_time": 2.0}]}
        )
        assert req.clips is not None
        assert len(req.clips) == 1
        assert req.story_title is None

    def test_update_title_only(self):
        req = StoryUpdateRequest.from_json({"story_title": "New Title"})
        assert req.clips is None
        assert req.story_title == "New Title"

    def test_empty_update_rejected(self):
        with pytest.raises(ContractError):
            StoryUpdateRequest.from_json({})

    def test_clips_must_be_list_of_objects(self):
        with pytest.raises(ContractError):
            StoryUpdateRequest.from_json({"clips": ["not an object"]})


# ---------------------------------------------------------------------------
# StoryExportRequest / StoryClip
# ---------------------------------------------------------------------------


class TestStoryClip:
    def test_numeric_seconds(self):
        clip = StoryClip.from_json(
            {"start_time": 1.5, "end_time": 4.0, "title": "Hook"},
        )
        assert clip.start_time == 1.5
        assert clip.end_time == 4.0
        assert clip.title == "Hook"

    def test_timecode_strings(self):
        clip = StoryClip.from_json(
            {"start_time": "00:01:30", "end_time": "00:02:00"},
        )
        assert clip.start_time == 90.0
        assert clip.end_time == 120.0

    def test_mm_ss_timecode(self):
        clip = StoryClip.from_json({"start_time": "01:30", "end_time": "02:00"})
        assert clip.start_time == 90.0
        assert clip.end_time == 120.0

    def test_numeric_string(self):
        clip = StoryClip.from_json({"start_time": "3.5", "end_time": "5"})
        assert clip.start_time == 3.5
        assert clip.end_time == 5.0

    def test_invalid_timecode(self):
        with pytest.raises(ContractError):
            StoryClip.from_json({"start_time": "nope", "end_time": 1.0})

    def test_bool_rejected_for_seconds(self):
        # bool is a subclass of int in Python — explicit guard needed.
        with pytest.raises(ContractError):
            StoryClip.from_json({"start_time": True, "end_time": 1.0})

    def test_title_must_be_string(self):
        with pytest.raises(ContractError):
            StoryClip.from_json(
                {"start_time": 0, "end_time": 1, "title": 123},
            )

    def test_order_must_be_int_when_provided(self):
        with pytest.raises(ContractError):
            StoryClip.from_json(
                {"start_time": 0, "end_time": 1, "order": "first"},
            )


class TestStoryExportRequest:
    def test_minimal(self):
        req = StoryExportRequest.from_json(
            {"clips": [{"start_time": 0, "end_time": 5}]},
        )
        assert len(req.clips) == 1
        assert req.story_title == "Story"
        assert req.framerate is None
        assert req.platform is None

    def test_full(self):
        req = StoryExportRequest.from_json(
            {
                "clips": [
                    {"start_time": 0, "end_time": 5, "title": "A"},
                    {"start_time": 5, "end_time": 8, "title": "B"},
                ],
                "story_title": "My Story",
                "framerate": 23.976,
                "platform": "fcpxml",
            }
        )
        assert req.story_title == "My Story"
        assert req.framerate == pytest.approx(23.976)
        assert req.platform == "fcpxml"

    def test_no_clips(self):
        with pytest.raises(ContractError) as exc_info:
            StoryExportRequest.from_json({"clips": []})
        assert exc_info.value.field == "clips"

    def test_missing_clips(self):
        with pytest.raises(ContractError):
            StoryExportRequest.from_json({})

    def test_framerate_must_be_number(self):
        with pytest.raises(ContractError):
            StoryExportRequest.from_json(
                {
                    "clips": [{"start_time": 0, "end_time": 1}],
                    "framerate": "fast",
                }
            )


# ---------------------------------------------------------------------------
# FCPXMLExportRequest
# ---------------------------------------------------------------------------


class TestFCPXMLExportRequest:
    def test_default_to_labels(self):
        req = FCPXMLExportRequest.from_json({})
        assert req.types == frozenset({"labels"})

    def test_explicit_types_list(self):
        req = FCPXMLExportRequest.from_json({"types": ["labels", "social"]})
        assert req.types == frozenset({"labels", "social"})

    def test_legacy_all(self):
        req = FCPXMLExportRequest.from_json({"type": "all"})
        assert req.types == frozenset(EXPORT_TYPES)

    def test_legacy_selects_alias(self):
        req = FCPXMLExportRequest.from_json({"type": "selects"})
        assert req.types == frozenset({"labels"})

    def test_legacy_clips_alias(self):
        req = FCPXMLExportRequest.from_json({"type": "clips"})
        assert req.types == frozenset({"labels"})

    def test_unknown_type(self):
        with pytest.raises(ContractError):
            FCPXMLExportRequest.from_json({"type": "bogus"})

    def test_unknown_in_types_list(self):
        with pytest.raises(ContractError):
            FCPXMLExportRequest.from_json({"types": ["labels", "bogus"]})

    def test_empty_types_list_falls_through_to_default(self):
        # Empty list is falsy, so the route falls through to ``type``.
        req = FCPXMLExportRequest.from_json({"types": []})
        assert req.types == frozenset({"labels"})

    def test_types_with_only_blank_strings_rejected(self):
        with pytest.raises(ContractError):
            FCPXMLExportRequest.from_json({"types": ["   ", ""]})

    def test_case_insensitive(self):
        req = FCPXMLExportRequest.from_json({"types": ["LABELS", "Social"]})
        assert req.types == frozenset({"labels", "social"})


# ---------------------------------------------------------------------------
# safe_parse adapter
# ---------------------------------------------------------------------------


class TestSafeParse:
    def test_success(self):
        parsed, env = safe_parse(ChatRequest, {"message": "hi"})
        assert env is None
        assert isinstance(parsed, ChatRequest)
        assert parsed.message == "hi"

    def test_error(self):
        parsed, env = safe_parse(ChatRequest, {})
        assert parsed is None
        assert env is not None
        assert env.ok is False
        assert env.field == "message"
        assert env.to_dict()["ok"] is False
