"""Golden-fixture regression tests for the FCPXML writer.

Locks the byte-level output of ``write_selects_as_new_project`` and
``write_markers_on_timeline`` against accidental drift. Any change in
serialization (whitespace, attribute ordering, namespace handling, project
naming, marker encoding, etc.) will fail these tests, forcing a deliberate
refresh of the golden artifact.

The inputs are fully synthetic and self-contained — there is no external
fixture dependency, so this suite runs the same on any developer machine and
in CI.

To deliberately update goldens after an intentional behavior change, run:

    UPDATE_FCPXML_GOLDENS=1 pytest tests/test_fcpxml_golden.py

and commit the updated files under ``tests/fixtures/fcpxml_golden/``.
"""

from __future__ import annotations

import os
import sys
import textwrap
from pathlib import Path

import pytest
from lxml import etree

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from doza_assist.fcpxml import (  # noqa: E402
    Select,
    parse_fcpxml,
    write_markers_on_timeline,
    write_selects_as_new_project,
)


GOLDEN_DIR = Path(__file__).parent / "fixtures" / "fcpxml_golden"


# ---------- synthetic inputs -------------------------------------------------

# A self-contained mc-clip FCPXML. Asset paths are placed under /tmp/doza-test
# so the writer's verbatim resources splice produces stable bytes regardless
# of who runs the test. The audio file does not need to exist for writer
# tests — parser only reads file:// URLs as attribute strings.
MC_CLIP_FIXTURE = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE fcpxml>
    <fcpxml version="1.14">
        <resources>
            <format id="r1" name="FFVideoFormat1080p2398" frameDuration="1001/24000s" width="1920" height="1080"/>
            <asset id="r2" name="VideoAngle" start="0s" duration="240000/24000s" hasVideo="1" videoSources="1">
                <media-rep kind="original-media" src="file:///tmp/doza-test/video.mov"/>
            </asset>
            <asset id="r3" name="AudioAngle" start="0s" duration="240000/24000s" hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000">
                <media-rep kind="original-media" src="file:///tmp/doza-test/audio.wav"/>
            </asset>
            <media id="r4" name="Multicam">
                <multicam format="r1">
                    <mc-angle name="Video" angleID="vid-angle-1">
                        <asset-clip ref="r2" offset="0s" duration="240000/24000s"/>
                    </mc-angle>
                    <mc-angle name="Audio" angleID="aud-angle-1">
                        <asset-clip ref="r3" offset="0s" duration="240000/24000s" audioRole="dialogue"/>
                    </mc-angle>
                </multicam>
            </media>
        </resources>
        <library location="file:///tmp/doza-test/Library.fcpbundle/">
            <event name="Test Event">
                <project name="Test Multicam Project">
                    <sequence format="r1" duration="240000/24000s" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
                        <spine>
                            <mc-clip ref="r4" offset="0s" name="multicam" duration="240000/24000s">
                                <mc-source angleID="vid-angle-1" srcEnable="video"/>
                                <mc-source angleID="aud-angle-1" srcEnable="audio"/>
                            </mc-clip>
                        </spine>
                    </sequence>
                </project>
            </event>
        </library>
    </fcpxml>
""")


# A self-contained sync-clip FCPXML. Used to lock the asset-clip routing
# branch of write_selects_as_new_project and the sync-clip marker injection
# branch of write_markers_on_timeline.
SYNC_CLIP_FIXTURE = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE fcpxml>
    <fcpxml version="1.14">
        <resources>
            <format id="r1" name="FFVideoFormat1080p2398" frameDuration="1001/24000s" width="1920" height="1080"/>
            <asset id="r2" name="Dialogue" start="0s" duration="240000/24000s" hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000">
                <media-rep kind="original-media" src="file:///tmp/doza-test/dialogue.wav"/>
            </asset>
        </resources>
        <library location="file:///tmp/doza-test/Library.fcpbundle/">
            <event name="Sync Event">
                <project name="Test Sync Project">
                    <sequence format="r1" duration="240000/24000s" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
                        <spine>
                            <sync-clip offset="0s" duration="240000/24000s" name="sync-clip">
                                <asset-clip ref="r2" offset="0s" duration="240000/24000s" audioRole="dialogue"/>
                                <sync-source sourceID="storyline">
                                    <audio-role-source role="dialogue.dialogue-1" active="1"/>
                                </sync-source>
                            </sync-clip>
                        </spine>
                    </sequence>
                </project>
            </event>
        </library>
    </fcpxml>
""")


GOLDEN_SELECTS = [
    Select(start_seconds=2.0, end_seconds=5.0, label="Hook", kind="strong"),
    Select(start_seconds=6.0, end_seconds=8.0, label="Beat", kind="standard"),
    Select(start_seconds=8.5, end_seconds=9.5, label="Followup?", kind="question", note="check"),
]


# ---------- helpers ----------------------------------------------------------

def _golden_path(name: str) -> Path:
    return GOLDEN_DIR / name


def _assert_or_update_golden(actual: bytes, name: str) -> None:
    """Compare ``actual`` to the on-disk golden, or write it on first run.

    When the env var ``UPDATE_FCPXML_GOLDENS=1`` is set, rewrites the file
    instead of comparing. Goldens are stored as bytes to preserve exact
    serialization (including whitespace, attribute order, and line endings).
    """
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    path = _golden_path(name)

    if os.environ.get("UPDATE_FCPXML_GOLDENS") == "1" or not path.exists():
        path.write_bytes(actual)
        if not path.exists():  # pragma: no cover — defensive
            pytest.fail(f"failed to write golden {path}")
        if os.environ.get("UPDATE_FCPXML_GOLDENS") == "1":
            pytest.skip(f"updated golden: {path}")
        # First-run write — we just generated the baseline; subsequent runs
        # will compare. Treat first run as passing.
        return

    expected = path.read_bytes()
    if actual != expected:
        # Write a .actual file alongside the golden to make diffs easy.
        actual_path = path.with_suffix(path.suffix + ".actual")
        actual_path.write_bytes(actual)
        pytest.fail(
            f"golden mismatch for {path.name}.\n"
            f"  expected: {len(expected)} bytes\n"
            f"  actual:   {len(actual)} bytes (written to {actual_path.name})\n"
            f"If the change is intentional, run: "
            f"UPDATE_FCPXML_GOLDENS=1 pytest {Path(__file__).name}"
        )


# ---------- mc-clip goldens --------------------------------------------------

class TestMulticamGoldens:
    @pytest.fixture(scope="class")
    def parsed(self, tmp_path_factory):
        # parse_fcpxml accepts a path; write the synthetic fixture to a temp
        # file first so the parser's behavior matches the production path.
        d = tmp_path_factory.mktemp("fcpxml_golden_mc")
        f = d / "input.fcpxml"
        f.write_text(MC_CLIP_FIXTURE)
        return parse_fcpxml(f)

    def test_selects_as_new_project_byte_stable(self, parsed):
        out = write_selects_as_new_project(
            parsed, GOLDEN_SELECTS, project_name="Doza Selects (Test)",
            event_name="Doza Test Event",
        )
        # Sanity: round-trips through the parser. If this breaks, the writer
        # itself is malformed — golden compare will also fail but this is a
        # clearer signal.
        etree.fromstring(out)
        _assert_or_update_golden(out, "mc_selects_as_new_project.fcpxml")

    def test_markers_on_timeline_byte_stable(self, parsed):
        out = write_markers_on_timeline(parsed, GOLDEN_SELECTS)
        etree.fromstring(out)
        _assert_or_update_golden(out, "mc_markers_on_timeline.fcpxml")


# ---------- sync-clip goldens ------------------------------------------------

class TestSyncClipGoldens:
    @pytest.fixture(scope="class")
    def parsed(self, tmp_path_factory):
        d = tmp_path_factory.mktemp("fcpxml_golden_sync")
        f = d / "input.fcpxml"
        f.write_text(SYNC_CLIP_FIXTURE)
        return parse_fcpxml(f)

    def test_selects_as_new_project_byte_stable(self, parsed):
        out = write_selects_as_new_project(
            parsed, GOLDEN_SELECTS, project_name="Doza Selects (Sync)",
            event_name="Doza Sync Event",
        )
        etree.fromstring(out)
        _assert_or_update_golden(out, "sync_selects_as_new_project.fcpxml")

    def test_markers_on_timeline_byte_stable(self, parsed):
        out = write_markers_on_timeline(parsed, GOLDEN_SELECTS)
        etree.fromstring(out)
        _assert_or_update_golden(out, "sync_markers_on_timeline.fcpxml")


# ---------- meta-test: verify the harness itself works ----------------------

class TestGoldenHarness:
    """Sanity checks on _assert_or_update_golden so a busted harness doesn't
    silently mask real regressions."""

    def test_writes_then_compares(self, tmp_path, monkeypatch):
        # Point GOLDEN_DIR at a tmp dir for this test only.
        monkeypatch.setattr(
            sys.modules[__name__], "GOLDEN_DIR", tmp_path / "goldens"
        )
        # First call writes the golden and returns without error.
        _assert_or_update_golden(b"hello world", "harness.bin")
        assert (tmp_path / "goldens" / "harness.bin").read_bytes() == b"hello world"
        # Second call with same bytes passes silently.
        _assert_or_update_golden(b"hello world", "harness.bin")

    def test_mismatch_fails_and_writes_actual(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            sys.modules[__name__], "GOLDEN_DIR", tmp_path / "goldens"
        )
        _assert_or_update_golden(b"baseline", "harness.bin")
        with pytest.raises(pytest.fail.Exception, match="golden mismatch"):
            _assert_or_update_golden(b"changed", "harness.bin")
        # The .actual sidecar should exist for diffing.
        assert (tmp_path / "goldens" / "harness.bin.actual").read_bytes() == b"changed"
