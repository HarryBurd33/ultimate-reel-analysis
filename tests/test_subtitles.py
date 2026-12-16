import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "read_subtitles.py"


def read_subtitles(*args):
    return subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60,
    )


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "media tests require ffmpeg and ffprobe on PATH",
)
class TestEmbeddedSubtitles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture_dir = tempfile.TemporaryDirectory(prefix="reel-test-subtitles-")
        cls.addClassCleanup(fixture_dir.cleanup)
        root = Path(fixture_dir.name)
        english = root / "english.srt"
        spanish = root / "spanish.srt"
        english.write_text(
            "1\n00:00:01,250 --> 00:00:02,500\n<i>Welcome.</i>\n\n"
            "2\n00:00:02,250 --> 00:00:03,000\nHello again.\n",
            encoding="utf-8",
        )
        spanish.write_text("1\n00:00:00,500 --> 00:00:02,000\nBuenos días.\n", encoding="utf-8")
        cls.multilingual = root / "multilingual.mkv"
        cls.single = root / "single.mp4"
        cls.no_tracks = root / "no-tracks.mp4"
        cls.empty_track = root / "empty-track.mkv"
        cls.ffmpeg(
            "-f", "lavfi", "-i", "color=black:size=96x64:rate=5:duration=4",
            "-i", english, "-i", spanish, "-map", "0:v", "-map", "1:s", "-map", "2:s",
            "-c:v", "mpeg4", "-threads:v", "1", "-c:s", "srt", "-metadata:s:s:0", "language=eng",
            "-metadata:s:s:1", "language=spa", "-output_ts_offset", "5", cls.multilingual,
        )
        cls.ffmpeg(
            "-i", cls.multilingual, "-map", "0:v", "-map", "0:s:1", "-c:v", "copy",
            "-c:s", "mov_text", cls.single,
        )
        cls.ffmpeg("-i", cls.multilingual, "-map", "0:v", "-c", "copy", cls.no_tracks)
        cls.ffmpeg(
            "-i", cls.multilingual, "-map", "0:v", "-map", "0:s:0", "-c", "copy",
            "-t", "1", cls.empty_track,
        )

    @staticmethod
    def ffmpeg(*args):
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", *args],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Could not generate synthetic subtitle clip. {result.stderr}")

    def read_json(self, *args):
        result = read_subtitles(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_failure(self, message, *args):
        result = read_subtitles(*args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_list_and_choose_by_absolute_index(self):
        tracks = self.read_json(self.multilingual, "--list")["tracks"]
        self.assertEqual(tracks, [
            {"index": 1, "codec": "subrip", "language": "eng"},
            {"index": 2, "codec": "subrip", "language": "spa"},
        ])
        report = self.read_json(self.multilingual, "--stream", "1")
        self.assertEqual(report["source"], "embedded_subtitles")
        self.assertEqual(report["track"], tracks[0])
        self.assertEqual(report["segments"], [
            {"text": "Welcome.", "start": 1.25, "end": 2.5},
            {"text": "Hello again.", "start": 2.25, "end": 3.0},
        ])
        self.assertTrue(any("overlap" in warning for warning in report["warnings"]))
        self.assert_failure("Multiple subtitle streams", self.multilingual)
        self.assert_failure("No embedded subtitle stream at index 0", self.multilingual, "--stream", "0")

    def test_single_mov_text_track_keeps_unicode_and_times(self):
        report = self.read_json(self.single)
        self.assertEqual(report, {
            "source": "embedded_subtitles",
            "track": {"index": 1, "codec": "mov_text", "language": "spa"},
            "segments": [{"text": "Buenos días.", "start": 0.5, "end": 2.0}],
            "warnings": [],
        })

    def test_missing_or_empty_tracks(self):
        self.assertEqual(self.read_json(self.no_tracks, "--list"), {"tracks": []})
        self.assert_failure("No embedded subtitle streams", self.no_tracks)
        self.assert_failure("No usable subtitle text", self.empty_track)


class TestSubtitleInput(unittest.TestCase):
    def test_rejects_urls_before_running_media_tools(self):
        result = read_subtitles("https://example.com/video.mp4", "--list")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("URLs and protocols are unsupported", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
