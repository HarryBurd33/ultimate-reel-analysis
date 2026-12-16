import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def run_command(*command):
    return subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=60
    )


def run_script(name, *args):
    return run_command(sys.executable, SCRIPTS / name, *args)


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "media tests require ffmpeg and ffprobe on PATH",
)
class TestMediaWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture_dir = tempfile.TemporaryDirectory(prefix="reel-test-media-")
        cls.addClassCleanup(fixture_dir.cleanup)
        cls.fixtures = Path(fixture_dir.name)
        cls.changing = cls.fixtures / "changing.mp4"
        cls.constant = cls.fixtures / "constant.mp4"
        cls.with_cover = cls.fixtures / "cover.mp4"
        cls.cover_only = cls.fixtures / "audio-with-cover.mp4"
        cover = cls.fixtures / "cover.jpg"

        cls.ffmpeg(
            "-f", "lavfi", "-i", "color=black:size=96x64:rate=5:duration=4.4",
            "-f", "lavfi", "-i", "color=white:size=96x64:rate=5:duration=3.6",
            "-f", "lavfi", "-i", "sine=frequency=400:sample_rate=16000:duration=8",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[video]",
            "-map", "[video]", "-map", "2:a",
            "-c:v", "mpeg4", "-threads:v", "1", "-c:a", "aac", cls.changing,
        )
        cls.ffmpeg(
            "-f", "lavfi", "-i", "color=black:size=96x64:rate=5:duration=8",
            "-c:v", "mpeg4", "-threads:v", "1", cls.constant,
        )
        cls.ffmpeg(
            "-f", "lavfi", "-i", "color=yellow:size=256x256:duration=1",
            "-frames:v", "1", "-c:v", "mjpeg", "-threads:v", "1", cover,
        )
        cls.ffmpeg(
            "-i", cls.changing, "-i", cover, "-map", "0:v:0", "-map", "1:v:0",
            "-c", "copy", "-disposition:v:1", "attached_pic", cls.with_cover,
        )
        cls.ffmpeg(
            "-i", cls.changing, "-i", cover, "-map", "0:a:0", "-map", "1:v:0",
            "-c", "copy", "-disposition:v:0", "attached_pic", cls.cover_only,
        )

    @staticmethod
    def ffmpeg(*args):
        result = run_command("ffmpeg", "-hide_banner", "-loglevel", "error", *args)
        if result.returncode != 0:
            raise RuntimeError(f"Could not generate synthetic test clip: {result.stderr}")

    def setUp(self):
        working_dir = tempfile.TemporaryDirectory(prefix="reel-test-run-")
        self.addCleanup(working_dir.cleanup)
        self.work = Path(working_dir.name)

    def sample(self, source, name, *args):
        output = self.work / name
        result = run_script("sample_reel.py", source, "--out", output, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((output / "timeline.json").read_text(encoding="utf-8"))
        return output, manifest

    def test_full_clip_samples_opening_and_ending_regardless_of_visual_changes(self):
        output, changing = self.sample(self.changing, "changing")
        _, constant = self.sample(self.constant, "constant")
        self.assertTrue(changing["has_audio"])
        self.assertFalse(constant["has_audio"])
        self.assertAlmostEqual(changing["duration_seconds"], 8.0, delta=0.1)
        self.assertEqual(changing["failures"], [])

        for manifest in (changing, constant):
            with self.subTest(has_audio=manifest["has_audio"]):
                frames = manifest["frames"]
                times = [frame["time_seconds"] for frame in frames]
                self.assertEqual(times, sorted(set(times)))
                self.assertLessEqual(len(frames), 48)
                self.assertLessEqual(times[0], 0.25)
                self.assertGreaterEqual(times[-1], 7.5)
                self.assertGreaterEqual(sum(time < 3 for time in times), 5)
                self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), 3)

        constant_requests = {
            frame["requested_time_seconds"] for frame in constant["frames"]
            if frame["reason"] != "scene change"
        }
        changing_requests = {
            frame["requested_time_seconds"] for frame in changing["frames"]
        }
        self.assertTrue(constant_requests.issubset(changing_requests))
        scene_times = [
            frame["time_seconds"] for frame in changing["frames"]
            if frame["reason"] == "scene change"
        ]
        self.assertTrue(any(abs(time - 4.4) <= 0.2 for time in scene_times), scene_times)
        frame_paths = [output / frame["file"] for frame in changing["frames"]]
        self.assertTrue(all(path.is_file() for path in frame_paths))
        self.assertNotEqual(frame_paths[0].read_bytes(), frame_paths[-1].read_bytes())

    def test_selected_range_uses_moving_video_instead_of_attached_cover(self):
        _, timeline = self.sample(self.with_cover, "selected", "--start", "2", "--end", "6")
        self.assertFalse(timeline["has_audio"])
        self.assertEqual(timeline["video_stream_index"], 0)
        self.assertEqual(timeline["range_start_seconds"], 2)
        self.assertEqual(timeline["range_end_seconds"], 6)
        times = [frame["time_seconds"] for frame in timeline["frames"]]
        self.assertAlmostEqual(times[0], 2, delta=0.25)
        self.assertAlmostEqual(times[-1], 6, delta=0.5)
        self.assertTrue(all(2 <= time <= 6 for time in times))

    def test_detail_preserves_resolution_and_decoded_clock_through_a_change(self):
        demo = SCRIPTS.parent / "examples" / "export-demo.mp4"
        output, report = self.sample(demo, "detail", "--detail", "--start", "5.8", "--end", "6.3")
        self.assertEqual(report["mode"], "detail")
        self.assertEqual(report["scene_scan"]["windows"], [])
        frames = report["frames"]
        times = [frame["time_seconds"] for frame in frames]
        self.assertEqual(times, sorted(set(times)))
        self.assertTrue(all(5.8 <= time < 6.3 for time in times))
        self.assertGreaterEqual(len(times), 5)
        self.assertAlmostEqual(times[0], 70 / 12, places=4)
        self.assertNotEqual(times[0], frames[0]["requested_time_seconds"])
        self.assertTrue(any(abs(t - 6) < 0.001 for t in times))
        path = output / frames[0]["file"]
        result = run_command(
            "ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", path,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        stream = json.loads(result.stdout)["streams"][0]
        self.assertEqual((stream["width"], stream["height"]), (1100, 680))
        if report["previews"]:
            for name in report["previews"]:
                self.assertTrue((output / name).read_bytes().startswith(b"\xff\xd8"))
        else:
            self.assertTrue(any("preview" in limit for limit in report["limits"]))

    def test_detail_rejects_long_ranges_before_writing(self):
        output = self.work / "too-long"
        result = run_script("sample_reel.py", self.constant, "--detail", "--out", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--detail", result.stderr)
        self.assertFalse(output.exists())

    def test_existing_output_directory_is_preserved(self):
        output = self.work / "existing"
        output.mkdir()
        marker = output / "do-not-overwrite.txt"
        marker.write_text("original", encoding="utf-8")
        result = run_script("sample_reel.py", self.constant, "--out", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(output.iterdir()), [marker])
        self.assertEqual(marker.read_text(encoding="utf-8"), "original")

    def test_audio_with_only_cover_art_has_no_footage(self):
        output = self.work / "cover-only"
        result = run_script("sample_reel.py", self.cover_only, "--out", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No video stream", result.stderr)
        self.assertFalse((output / "timeline.json").exists())

    def test_unfinalized_recording_can_be_stream_copied_for_sampling(self):
        live = self.work / "capture.mkv"
        self.ffmpeg("-i", self.changing, "-map", "0", "-c", "copy", "-live", "1", live)
        result = run_script("sample_reel.py", live, "--out", self.work / "first")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no duration header", result.stderr)
        recovered = self.work / "recovered.mkv"
        self.ffmpeg(
            "-n", "-protocol_whitelist", "file", "-f", "matroska", "-i", live,
            "-map", "0:V:0", "-map", "0:a?", "-c", "copy", recovered,
        )
        _, timeline = self.sample(recovered, "recovered-frames")
        self.assertTrue(timeline["has_audio"])
        self.assertGreater(timeline["frames"][-1]["time_seconds"], 7.5)

    def test_corrupt_video_fails_without_a_timeline(self):
        source = self.work / "corrupt.mp4"
        source.write_bytes(b"not an MP4 file")
        output = self.work / "failed"
        result = run_script("sample_reel.py", source, "--out", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((output / "timeline.json").exists())


class TestTranscriptWorkflow(unittest.TestCase):
    def setUp(self):
        working_dir = tempfile.TemporaryDirectory(prefix="reel-test-transcript-")
        self.addCleanup(working_dir.cleanup)
        self.work = Path(working_dir.name)

    def read_transcript(self, filename, contents):
        path = self.work / filename
        path.write_text(contents, encoding="utf-8")
        return run_script("read_transcript.py", path)

    def parse(self, filename, contents):
        result = self.read_transcript(filename, contents)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_provider_json_keeps_provenance_and_zero_start(self):
        supplied = {
            "ok": True,
            "data": {
                "kind": "transcript",
                "source": "audio",
                "segments": [{"start": 0, "duration": 3.44, "text": "Welcome."}],
                "account": "synthetic-metadata",
            },
        }
        parsed = self.parse("transcript.json", json.dumps(supplied))
        self.assertEqual(parsed["source"], "transcriptfetch_audio")
        self.assertEqual(parsed["segments"], [{"start": 0, "end": 3.44, "text": "Welcome."}])
        self.assertNotIn("synthetic-metadata", json.dumps(parsed))

    def test_srt_keeps_zero_overlaps_and_repeated_words(self):
        supplied = (
            "1\n00:00:00,000 --> 00:00:02,000\nRepeat.\n\n"
            "2\n00:00:01,500 --> 00:00:03,000\nRepeat.\n\n"
            "3\n00:00:04,000 --> 00:00:05,000\nDone.\n"
        )
        parsed = self.parse("subtitles.srt", supplied)
        self.assertEqual(parsed["source"], "srt")
        self.assertEqual([segment["start"] for segment in parsed["segments"]], [0, 1.5, 4])
        self.assertEqual([segment["end"] for segment in parsed["segments"]], [2, 3, 5])
        self.assertEqual([segment["text"] for segment in parsed["segments"]], ["Repeat.", "Repeat.", "Done."])
        self.assertTrue(parsed.get("warnings"))

    def test_vtt_cue_settings_and_plain_text_without_timing(self):
        vtt = self.parse("subtitles.VTT", "WEBVTT\n\n00:00.000 --> 00:01.500 align:start\nWelcome.\n")
        self.assertEqual(vtt["source"], "vtt")
        self.assertEqual(vtt["segments"], [{"start": 0, "end": 1.5, "text": "Welcome."}])
        plain = self.parse("transcript.txt", "Timing unavailable.\n")
        self.assertEqual(plain["source"], "plain_text")
        self.assertEqual(plain["segments"], [{"text": "Timing unavailable."}])

    def test_vtt_distinguishes_directives_from_cue_identifiers(self):
        supplied = (
            "WEBVTT\n\nREGION \t\nid:demo\nwidth:40%\n\n"
            "STYLE \t\n::cue { color: lime }\n\n"
            "NOTE\tproduction note\nIgnore this comment.\n\n"
            "STYLE Exterior\n00:00.000 --> 00:01.000\nOpening shot.\n \t\n \n"
            "REGION Lobby\n00:01.000 --> 00:02.000\nLobby shot.\n\n"
            " STYLE\n00:02.000 --> 00:03.000\nClosing shot.\n"
        )
        parsed = self.parse("named-cues.vtt", supplied)
        self.assertEqual(parsed, {
            "source": "vtt",
            "segments": [
                {"start": 0, "end": 1, "text": "Opening shot."},
                {"start": 1, "end": 2, "text": "Lobby shot."},
                {"start": 2, "end": 3, "text": "Closing shot."},
            ],
        })

    def test_vtt_voice_tags_retain_speakers_without_assigning_unlabeled_words(self):
        parsed = self.parse("voices.vtt", (
            "WEBVTT\n\n00:00.000 --> 00:02.000\n<v.host Ana &amp; Jo>One <b>step</b>.\n\n"
            "00:02.000 --> 00:05.000\n<v Ana>Why?</v>\n<v Jo>Two reasons.</v>\n\n"
            "00:05.000 --> 00:06.000\n[Music] <v Jo>First.</v> [Applause]\n"
        ))
        first, second, third = parsed["segments"]
        self.assertEqual(first, {"start": 0, "end": 2, "speaker": "Ana & Jo", "text": "One step."})
        self.assertNotIn("speaker", second)
        self.assertEqual(second["voice_spans"], [
            {"speaker": "Ana", "text": "Why?"}, {"speaker": "Jo", "text": "Two reasons."},
        ])
        self.assertEqual(third["text"], "[Music] First. [Applause]")
        self.assertNotIn("speaker", third)
        self.assertEqual(third["voice_spans"], [{"speaker": "Jo", "text": "First."}])

    def test_json_speaker_labels_keep_zero_and_exclude_unrelated_metadata(self):
        parsed = self.parse("voices.json", json.dumps([
            {"speaker": 0, "text": "Hello.", "account": "private"},
            {"speaker": "Guest", "text": "Morning."},
            {"speaker": False, "text": "Unknown."},
        ]))
        self.assertEqual(parsed["segments"], [
            {"text": "Hello.", "speaker": 0}, {"text": "Morning.", "speaker": "Guest"},
            {"text": "Unknown."},
        ])

    def test_invalid_inputs_fail_without_transcript_json(self):
        for filename, contents in (
            ("malformed.json", '{"segments": ['),
            ("no-cues.srt", "There are no subtitle cues in this file."),
            ("unsupported.csv", "time,text\n0,Welcome.\n"),
        ):
            with self.subTest(filename=filename):
                result = self.read_transcript(filename, contents)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
