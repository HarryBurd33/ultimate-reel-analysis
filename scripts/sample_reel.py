#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Adapted 2026-12-04 from video-eyes.py (MIT) and video-info.sh (GPLv3).
# Sources and copyright notices are in ATTRIBUTION.md.
# Changes: local-only inputs, bounded visual sampling, and frame PTS reporting.
# 2026-12-16: Add timestamped preview sheets and a detail pass for fleeting text.
"""Sample local video frames with FFmpeg. Requires Python 3.9+."""

import argparse
import json
import math
import re
import shutil
import stat
import subprocess
from fractions import Fraction
from pathlib import Path


MAX_FRAMES = 48
MAX_EDGE = 960
DETAIL_EDGE = 2160
DETAIL_FPS = 10
DETAIL_SECONDS = 4
SHEET_SIZE = 6
OPENING_SECONDS = 3.0
OPENING_STEP = 0.5
SCENE_THRESHOLD = 0.30
CONTAINERS = {
    ".mp4": "mov",
    ".m4v": "mov",
    ".mov": "mov",
    ".mkv": "matroska",
    ".webm": "matroska",
    ".avi": "avi",
}
TIMESTAMP = re.compile(r"\bpts_time:([+-]?[\d.]+(?:[eE][+-]?\d+)?)\b")


class SamplingError(Exception):
    """The input or local toolchain could not provide usable evidence."""


def run(command, timeout):
    return subprocess.run(command, capture_output=True, timeout=timeout, check=False)


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def positive(value):
    result = number(value)
    return result if result is not None and result > 0 else None


def seconds(value):
    return f"{value:.6f}"


def timestamps(stderr):
    for match in TIMESTAMP.finditer(stderr.decode(errors="replace")):
        result = number(match.group(1))
        if result is not None:
            yield result


def local_input(path):
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path) and not Path(path).drive:
        raise SamplingError("Pass a local video file path. URLs and protocols are unsupported.")
    source = Path(path).expanduser().resolve(strict=True)
    if not stat.S_ISREG(source.stat().st_mode):
        raise SamplingError("Pass a local regular video file.")

    demuxer = CONTAINERS.get(source.suffix.lower())
    if demuxer is None:
        raise SamplingError("Use a standalone MP4, M4V, MOV, MKV, WebM or AVI video.")

    # Force standalone demuxers so playlist references never reach auto-detection.
    options = ["-protocol_whitelist", "file", "-f", demuxer]
    if demuxer == "mov":
        options += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return options + ["-i", str(source)]


def probe(ffprobe, input_options):
    command = [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json"]
    result = run(command + input_options, timeout=25)
    if result.returncode != 0:
        raise SamplingError("FFprobe could not read the file as its indicated container.")
    try:
        data = json.loads(result.stdout)
    except (UnicodeError, ValueError) as error:
        raise SamplingError("FFprobe returned invalid metadata.") from error

    # Adapted from the video-info.sh stream rules. A cover image alone is not video.
    streams = data.get("streams", [])
    for stream in streams:
        if stream.get("codec_type") != "video":
            continue
        disposition = stream.get("disposition", {})
        if disposition.get("attached_pic") or disposition.get("still_image"):
            continue
        if stream.get("codec_name") == "mjpeg" and stream.get("avg_frame_rate") == "0/0":
            continue
        break
    else:
        raise SamplingError("No video stream found. Attached cover art and still-image streams are excluded.")

    stream_duration = positive(stream.get("duration"))
    container = data.get("format", {})
    media_start = number(container.get("start_time")) or 0.0
    stream_start = number(stream.get("start_time"))
    video_offset = max(0.0, stream_start - media_start) if stream_start is not None else 0.0
    video_end = video_offset + stream_duration if stream_duration else None
    duration = positive(container.get("duration"))
    if container.get("format_name") == "matroska,webm" and duration and 0 < media_start < duration:
        # Matroska can express segment duration from timestamp zero even with a delayed first packet.
        duration -= media_start
    duration = duration or video_end
    if duration is None:
        if container.get("format_name") == "matroska,webm":
            raise SamplingError(
                "The recording has no duration header. Stream-copy it into a new MKV "
                "using the README's browser-recording recovery command, then sample that file."
            )
        raise SamplingError("FFprobe could not establish a positive duration.")

    try:
        fps = positive(Fraction(stream.get("avg_frame_rate", "0/1"))) or 24.0
    except (ValueError, ZeroDivisionError):
        fps = 24.0
    return {
        "duration_seconds": duration,
        "video_end_seconds": min(duration, video_end) if video_end else duration,
        "video_stream_index": stream["index"],
        "has_audio": any(item.get("codec_type") == "audio" for item in streams),
    }, fps


def seek_command(ffmpeg, input_options, stream_index, start, length=None):
    # Seeking is media-relative. Preserve PTS with the container start time shifted to zero.
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info",
        "-copyts", "-start_at_zero", "-ss", seconds(start),
    ]
    if length is not None:
        command += ["-t", seconds(length)]
    return command + input_options + ["-map", f"0:{stream_index}", "-an", "-sn", "-dn"]


def scene_times(ffmpeg, input_options, stream_index, start, end):
    # video-eyes.py pairs FFmpeg's scene score with showinfo to timestamp changes.
    span = end - start
    if span <= 60:
        windows = [(start, end)]
    else:
        middle = (start + end) / 2
        windows = [(start, start + 18), (middle - 9, middle + 9), (end - 18, end)]

    cuts = []
    failed = 0
    for left, right in windows:
        command = seek_command(ffmpeg, input_options, stream_index, left, right - left)
        command += ["-vf", f"select='gt(scene,{SCENE_THRESHOLD})',showinfo", "-f", "null", "-"]
        try:
            result = run(command, timeout=30)
        except subprocess.TimeoutExpired:
            failed += 1
            continue
        if result.returncode != 0:
            failed += 1
            continue
        cuts.extend(pts for pts in timestamps(result.stderr) if left <= pts < right)

    summary = {
        "windows": [{"start_seconds": left, "end_seconds": right} for left, right in windows],
        "failed_windows": failed,
        "threshold": SCENE_THRESHOLD,
    }
    return sorted(set(cuts)), summary


def frame_requests(start, end, fps, cuts):
    # Retain video-eyes.py's dense opening and held-scene coverage, adapting
    # video-info.sh's duration tiers to a shared frame budget.
    span = end - start
    latest = max(start, end - min(1.0, 1.3 / fps))
    picks = {start: "range start"}
    if latest > start:
        picks[latest] = "range end"
    point = start + OPENING_STEP
    while point <= start + OPENING_SECONDS and point < latest:
        picks.setdefault(point, "opening")
        point += OPENING_STEP

    if span <= 60:
        period = 2.0
    elif span <= 180:
        period = 5.0
    elif span <= 600:
        period = 10.0
    else:
        period = 20.0
    period = max(period, span / 22)
    for index in range(1, 23):
        point = start + index * period
        if point >= latest:
            break
        picks.setdefault(point, "regular coverage")

    changes = []
    for point in cuts:
        if point >= latest or any(abs(point - baseline) < 0.11 for baseline in picks):
            continue
        if not changes or point - changes[-1] >= 0.11:
            changes.append(point)
    budget = MAX_FRAMES - len(picks)
    if len(changes) > budget:
        changes = [changes[round(index * (len(changes) - 1) / (budget - 1))] for index in range(budget)]
    picks.update(dict.fromkeys(changes, "scene change"))
    return sorted(picks.items())


def detail_requests(start, end, fps):
    # Sample the requested short window without depending on a scene change.
    picks = {}
    for i in range(DETAIL_SECONDS * DETAIL_FPS):
        point = start + i / DETAIL_FPS
        if point >= end:
            break
        picks[point] = "detail"
    latest = max(start, end - 1.3 / fps)
    picks.setdefault(latest, "range end")
    return sorted(picks.items())


def extract_frame(ffmpeg, input_options, stream_index, target, end, edge):
    command = seek_command(ffmpeg, input_options, stream_index, target)
    scale = (
        f"scale=w='min({edge},iw)':h='min({edge},ih)':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    command += [
        "-frames:v", "1", "-vf", f"{scale},showinfo",
        "-c:v", "mjpeg", "-q:v", "3", "-threads", "1", "-f", "image2pipe", "pipe:1",
    ]
    try:
        result = run(command, timeout=15)
    except subprocess.TimeoutExpired:
        return None, None, "FFmpeg timed out."
    if result.returncode != 0:
        return None, None, "FFmpeg could not decode or encode a frame."
    if not result.stdout.startswith(b"\xff\xd8") or not result.stdout.endswith(b"\xff\xd9"):
        return None, None, "FFmpeg returned no complete JPEG."
    pts = next(timestamps(result.stderr), None)
    if pts is None:
        return None, None, "FFmpeg did not report a frame timestamp."
    if pts < target - 0.002 or pts >= end:
        return None, None, "Decoded frame fell outside the requested time bounds."
    return pts, result.stdout, None


def sample(ffmpeg, input_options, stream_index, start, end, requests, edge, output):
    frames = []
    failures = []
    seen = set()
    for target, reason in requests:
        attempts = [target]
        if reason == "range end":
            attempts += [end - offset for offset in (0.3, 0.6, 1.0, 2.0, 4.0) if start <= end - offset < target]
        for seek in attempts:
            pts, jpeg, failure = extract_frame(ffmpeg, input_options, stream_index, seek, end, edge)
            if failure is None:
                break
            failures.append({
                "requested_time_seconds": round(seek, 6), "reason": reason, "error": failure,
            })
        if failure is not None or pts in seen:
            continue
        seen.add(pts)
        name = f"frames/frame-{len(frames) + 1:03d}.jpg"
        with (output / name).open("xb") as image:
            image.write(jpeg)
        frames.append({
            "file": name,
            "time_seconds": pts,
            "requested_time_seconds": round(seek, 6),
            "reason": reason,
        })
    return sorted(frames, key=lambda frame: frame["time_seconds"]), failures


def preview_sheets(ffmpeg, output, frames):
    """Pair each thumbnail with its decoded time, leaving the evidence JPEGs untouched."""
    sheets = []
    for offset in range(0, len(frames), SHEET_SIZE):
        page = frames[offset:offset + SHEET_SIZE]
        filters = [
            "scale=w=480:h=480:force_original_aspect_ratio=decrease:force_divisible_by=2",
            "pad=iw:ih+36:0:0:color=0x101826",
        ]
        for i, frame in enumerate(page):
            number = int(Path(frame["file"]).stem.split("-")[-1])
            label = f"#{number:03d}   {frame['time_seconds']:.3f} s"
            filters.append(
                f"drawtext=text='{label}':fontcolor=white:fontsize=20:x=10:y=h-28:"
                f"enable='eq(n,{i})'"
            )
        cols = min(3, len(page))
        filters.append(f"tile={cols}x{math.ceil(len(page) / cols)}:padding=4")
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "image2pipe", "-c:v", "mjpeg", "-i", "pipe:0",
            "-vf", ",".join(filters), "-frames:v", "1", "-c:v", "mjpeg",
            "-q:v", "3", "-threads", "1", "-f", "image2pipe", "pipe:1",
        ]
        images = b"".join((output / frame["file"]).read_bytes() for frame in page)
        try:
            result = subprocess.run(command, input=images, capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            break
        if result.returncode or not result.stdout.startswith(b"\xff\xd8") or not result.stdout.endswith(b"\xff\xd9"):
            break
        name = f"preview-{len(sheets) + 1:02d}.jpg"
        with (output / name).open("xb") as image:
            image.write(result.stdout)
        sheets.append(name)
    return sheets


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Path to a standalone local video")
    parser.add_argument("--out", required=True, help="New output directory under an existing parent")
    parser.add_argument("--start", type=float, default=0.0, help="Start in media-relative seconds")
    parser.add_argument("--end", type=float, help="Exclusive end in media-relative seconds")
    parser.add_argument(
        "--detail", action="store_true",
        help=f"Target {DETAIL_FPS} frames/s up to {DETAIL_EDGE}px for at most {DETAIL_SECONDS}s",
    )
    args = parser.parse_args(argv)

    try:
        input_options = local_input(args.input)
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise SamplingError("FFmpeg and FFprobe are required on PATH.")

        report, fps = probe(ffprobe, input_options)
        start = args.start
        end = report["video_end_seconds"] if args.end is None else args.end
        if not 0 <= start < end <= report["video_end_seconds"]:
            raise SamplingError("Require 0 <= start < end <= the end of the video stream.")
        if args.detail and end > start + DETAIL_SECONDS:
            raise SamplingError(f"Use --start and --end to limit --detail to {DETAIL_SECONDS} seconds.")
        output = Path(args.out).expanduser().absolute()
        try:
            output.mkdir(mode=0o700)
        except FileExistsError as error:
            raise SamplingError("--out must point to a new directory.") from error
        (output / "frames").mkdir(mode=0o700)

        index = report["video_stream_index"]
        if args.detail:
            scene_scan = {"windows": [], "failed_windows": 0, "threshold": None}
            requests = detail_requests(start, end, fps)
            edge = DETAIL_EDGE
        else:
            cuts, scene_scan = scene_times(ffmpeg, input_options, index, start, end)
            requests = frame_requests(start, end, fps, cuts)
            edge = MAX_EDGE
        frames, failures = sample(ffmpeg, input_options, index, start, end, requests, edge, output)
        previews = preview_sheets(ffmpeg, output, frames)
        report.update({
            "mode": "detail" if args.detail else "overview",
            "max_edge_pixels": edge,
            "range_start_seconds": start,
            "range_end_seconds": end,
            "time_basis": "time_seconds is decoded video PTS relative to the container start, "
                          "as printed by FFmpeg. requested_time_seconds is the seek target.",
            "scene_scan": scene_scan,
            "frames": frames,
            "previews": previews,
            "failures": failures,
            "limits": [
                "Sampled frames leave gaps. Scene-change guesses can miss cuts or react to motion.",
                "has_audio indicates stream presence only. This script does not listen or transcribe.",
            ],
        })
        if len(previews) * SHEET_SIZE < len(frames):
            report["limits"].append(
                "Some preview sheets are unavailable. Check individual frames and their decoded times."
            )
        timeline = output / "timeline.json"
        with timeline.open("x", encoding="utf-8") as destination:
            json.dump(report, destination, indent=2, allow_nan=False)
            destination.write("\n")
        if not frames:
            raise SamplingError(f"No usable frames decoded. See {timeline} for failed attempts.")
    except (SamplingError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"sample_reel: {error}\n")

    print(f"{len(frames)} frames, {len(failures)} failed seeks, "
          f"{scene_scan['failed_windows']} failed scene scans → {timeline}")


if __name__ == "__main__":
    main()
