#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Read embedded text subtitles from a standalone local video with FFmpeg."""

import argparse
import json
import shutil
import subprocess

from read_transcript import normalize
from sample_reel import SamplingError, local_input, run


def list_tracks(ffprobe, input_options):
    command = [
        ffprobe, "-v", "error", "-select_streams", "s", "-show_entries",
        "stream=index,codec_name:stream_tags=language", "-of", "json",
    ]
    result = run(command + input_options, timeout=25)
    if result.returncode != 0:
        raise SamplingError("FFprobe could not read the file as its indicated container.")
    try:
        streams = json.loads(result.stdout)["streams"]
        return [
            {
                "index": stream["index"],
                "codec": stream.get("codec_name"),
                "language": stream.get("tags", {}).get("language"),
            }
            for stream in streams
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise SamplingError("FFprobe returned invalid subtitle metadata.") from error


def select_track(tracks, index):
    if not tracks:
        raise SamplingError("No embedded subtitle streams found.")
    if index is None:
        if len(tracks) == 1:
            return tracks[0]
        raise SamplingError("Multiple subtitle streams found. Use --list and select one with --stream INDEX.")
    for track in tracks:
        if track["index"] == index:
            return track
    raise SamplingError(f"No embedded subtitle stream at index {index}. Use --list to see available streams.")


def extract_track(ffmpeg, input_options, track):
    index = track["index"]
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror",
        "-copyts", "-start_at_zero",
    ]
    command += input_options + [
        "-map", f"0:{index}", "-c:s", "srt", "-avoid_negative_ts", "disabled", "-f", "srt", "pipe:1",
    ]
    result = run(command, timeout=60)
    if result.returncode != 0:
        codec = track["codec"] or "unknown codec"
        raise SamplingError(
            f"FFmpeg could not decode stream {index} ({codec}) as text subtitles. "
            "Image-based subtitles and unsupported codecs cannot be extracted."
        )
    try:
        raw = result.stdout.decode("utf-8-sig")
    except UnicodeError as error:
        raise SamplingError(f"FFmpeg did not return UTF-8 text for subtitle stream {index}.") from error
    try:
        normalized = normalize(raw, ".srt")
    except ValueError as error:
        raise SamplingError(f"No usable subtitle text found in stream {index}.") from error
    return {
        "source": "embedded_subtitles",
        "track": track,
        "segments": normalized["segments"],
        "warnings": normalized.get("warnings", []),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Path to a standalone local video")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="List embedded subtitle tracks")
    mode.add_argument("--stream", type=int, metavar="INDEX", help="Absolute subtitle stream index")
    args = parser.parse_args(argv)

    try:
        input_options = local_input(args.input)
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise SamplingError("FFprobe is required on PATH.")
        tracks = list_tracks(ffprobe, input_options)
        if args.list:
            report = {"tracks": tracks}
        else:
            track = select_track(tracks, args.stream)
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise SamplingError("FFmpeg is required on PATH to extract subtitles.")
            report = extract_track(ffmpeg, input_options, track)
    except (SamplingError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"read_subtitles: {error}\n")

    print(json.dumps(report, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
