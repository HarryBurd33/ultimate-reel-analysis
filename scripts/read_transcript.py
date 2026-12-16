#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
#
# 2026-12-04: Original offline adapter for the TranscriptFetch export documented
# by the MIT-licensed TranscriptFetch/instagram-transcript-skill at
# ff7bc6b874927754e3dd4557a5e99cedfcfc69cb and the provider API reference.
# https://github.com/TranscriptFetch/instagram-transcript-skill/blob/ff7bc6b874927754e3dd4557a5e99cedfcfc69cb/skills/instagram-transcript/SKILL.md
# https://transcriptfetch.com/docs/instagram/transcript
# 2026-12-16: Preserve WebVTT voice annotations and JSON speaker labels.
"""Normalize an existing local transcript to JSON, retaining its relative clock."""

import argparse
import html
import json
import math
import re
import sys
from decimal import Decimal
from pathlib import Path


TIMESTAMP = re.compile(
    r"(?:(?P<hours>[0-9]{2,}):)?(?P<minutes>[0-5][0-9]):"
    r"(?P<seconds>[0-5][0-9])[.,](?P<milliseconds>[0-9]{3})"
)
CUE_TAG = re.compile(
    r"</?(?:b|c|font|i|lang|ruby|rt|u|v)(?=[.\s/>])[^>]*>"
    r"|<[0-9]{2,}:[0-9]{2}(?::[0-9]{2})?\.[0-9]{3}>",
    re.IGNORECASE,
)
VOICE_TAG = re.compile(r"<v(?:\.[^\s.>]+)*[ \t]+([^>\n]+)>|</v>", re.IGNORECASE)


def cue_text(payload):
    return html.unescape(CUE_TAG.sub("", payload)).strip()


def add_voice_labels(item, payload):
    """Keep named spans distinct when a WebVTT cue contains several voices."""
    speaker = None
    spans = []
    offset = 0
    for tag in VOICE_TAG.finditer(payload):
        if speaker:
            text = cue_text(payload[offset:tag.start()])
            if text:
                spans.append({"speaker": speaker, "text": text})
        speaker = html.unescape(tag[1]).strip() if tag[1] else None
        offset = tag.end()
    if speaker:
        text = cue_text(payload[offset:])
        if text:
            spans.append({"speaker": speaker, "text": text})
    if len(spans) == 1 and spans[0]["text"] == item["text"]:
        item["speaker"] = spans[0]["speaker"]
    elif spans:
        item["voice_spans"] = spans


def numeric_time(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError
    return value


def clock_time(value):
    match = TIMESTAMP.fullmatch(value)
    if match is None:
        raise ValueError
    return (
        int(match["hours"] or "0") * 3600
        + int(match["minutes"]) * 60
        + int(match["seconds"])
        + int(match["milliseconds"]) / 1000
    )


def segment(text, start, end, warnings):
    item = {"text": text}
    if start is not None and end is not None and end < start:
        warnings.add("A segment's end precedes its start. Its time range was omitted.")
        return item
    if start is not None:
        item["start"] = start
    if end is not None:
        item["end"] = end
    return item


def parse_subtitles(raw, source, warnings):
    blocks = re.split(r"\n(?:[ \t]*\n)+", raw.strip())
    if source == "vtt":
        header, *blocks = blocks
        if not re.fullmatch(r"WEBVTT(?:[ \t].*)?", header.split("\n", 1)[0]):
            raise ValueError("WebVTT input requires a WEBVTT header.")
        if any(line.startswith("X-TIMESTAMP-MAP=") for line in header.splitlines()[1:]):
            warnings.add("WebVTT timestamp mapping was ignored. Times use the cue clock.")

    segments = []
    for block in blocks:
        if not block:
            continue
        lines = block.split("\n")
        if source == "vtt":
            # STYLE and REGION stand alone. NOTE may include an inline comment.
            first = lines[0].rstrip(" \t")
            is_note = first == "NOTE" or first.startswith(("NOTE ", "NOTE\t"))
            if is_note or first in {"STYLE", "REGION"}:
                continue

        # A cue may have one ID line before its timing line.
        timing_index = 0 if "-->" in lines[0] else 1
        if len(lines) <= timing_index or "-->" not in lines[timing_index]:
            warnings.add("A subtitle block without a recognizable timing line was skipped.")
            continue
        payload = "\n".join(lines[timing_index + 1:])
        text = cue_text(payload)
        if not text:
            warnings.add("An empty subtitle cue was skipped.")
            continue

        left, right = lines[timing_index].split("-->", 1)
        bounds = right.split()
        try:
            start = clock_time(left.strip())
            end = clock_time(bounds[0] if bounds else "")
        except (ValueError, OverflowError):
            warnings.add("Invalid subtitle timing was omitted.")
            start = end = None
        item = segment(text, start, end, warnings)
        if source == "vtt":
            add_voice_labels(item, payload)
        segments.append(item)
    return segments


def read_bound(item, key, warnings):
    try:
        return numeric_time(item.get(key))
    except (ValueError, OverflowError):
        warnings.add(f"An invalid segment {key} field was omitted.")
        return None


def parse_json(raw, warnings):
    document = json.loads(raw)
    source = "json"
    if isinstance(document, dict) and "ok" in document:
        data = document.get("data")
        if document["ok"] is not True or not isinstance(data, dict) or data.get("kind") != "transcript":
            raise ValueError("Expected a completed single-transcript response.")
        source = {
            "audio": "transcriptfetch_audio",
            "captions": "transcriptfetch_captions",
        }.get(str(data.get("source")), "transcriptfetch_transcript")
        document = data

    if not isinstance(document, (list, dict)):
        raise ValueError("Expected a transcript object or segment array.")
    if isinstance(document, dict):
        items = document.get("segments", [])
        fallback_text = document.get("text")
    else:
        items = document
        fallback_text = None
    if not isinstance(items, list):
        warnings.add("The JSON segment list was unavailable.")
        items = []

    segments = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
            warnings.add("A segment without transcript text was skipped.")
            continue
        start = read_bound(item, "start", warnings)
        end = read_bound(item, "end", warnings)
        if start is not None and end is None:
            duration = read_bound(item, "duration", warnings)
            if duration is not None:
                # Add decimal seconds so a shared cue boundary does not appear to overlap.
                total = float(Decimal(str(start)) + Decimal(str(duration)))
                if math.isfinite(total):
                    end = total
                else:
                    warnings.add("A segment duration was omitted because the end was out of range.")
        cue = segment(item["text"].strip(), start, end, warnings)
        speaker = item.get("speaker")
        if isinstance(speaker, str) and speaker.strip():
            cue["speaker"] = speaker.strip()
        elif type(speaker) is int:
            cue["speaker"] = speaker
        segments.append(cue)

    if not segments and isinstance(fallback_text, str) and fallback_text.strip():
        segments.append({"text": fallback_text.strip()})
    return source, segments


def note_timing_limits(segments, warnings):
    starts = [item["start"] for item in segments if "start" in item]
    if len(starts) < len(segments):
        warnings.add("Some transcript text has no start time.")
    if starts != sorted(starts):
        warnings.add("Segment starts are out of order. The original order was kept.")

    ranges = sorted(
        (item["start"], item["end"])
        for item in segments
        if "start" in item and "end" in item and item["end"] > item["start"]
    )
    previous_end = 0
    for start, end in ranges:
        if start < previous_end:
            warnings.add("Some segment time ranges overlap. The original cues were kept.")
            break
        previous_end = end


def normalize(raw, extension):
    warnings = set()
    if extension == ".json":
        source, segments = parse_json(raw, warnings)
    elif extension in {".srt", ".vtt"}:
        source = extension[1:]
        segments = parse_subtitles(raw, source, warnings)
    else:
        source = "plain_text"
        segments = [{"text": raw.strip()}] if raw.strip() else []

    if not segments:
        raise ValueError("No transcript text was found in the input.")
    note_timing_limits(segments, warnings)
    result = {"source": source, "segments": segments}
    if warnings:
        result["warnings"] = sorted(warnings)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="local UTF-8 .srt, .vtt, .json, or .txt file")
    path = parser.parse_args().input
    extension = path.suffix.lower()
    if extension not in {".srt", ".vtt", ".json", ".txt"}:
        parser.exit(1, "Unsupported transcript format. Use .srt, .vtt, .json, or .txt.\n")
    try:
        if not path.is_file():
            raise OSError
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        parser.exit(1, "Could not read the local transcript as UTF-8.\n")
    try:
        result = normalize(raw, extension)
    except (json.JSONDecodeError, RecursionError):
        parser.exit(1, "Invalid transcript JSON.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
