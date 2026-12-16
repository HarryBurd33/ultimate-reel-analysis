# Ultimate Reel Analysis

Give Codex a Reel, short video or screen recording and ask for the part you need. Get a short summary, pull out exact details with timestamps, or follow a reference back to the full interview, paper, product or repository. You can also check a claim, study the editing or verify whether a workflow is free through the final export.

> Use $ultimate-reel-analysis to summarize this in two sentences, list every tool shown with a timestamp, and find the original study the presenter mentions. Tell me how you matched it.

## Try it in one minute

1. Download [the installable ZIP](https://github.com/HarryBurd33/ultimate-reel-analysis/releases/latest/download/ultimate-reel-analysis.zip). Extract the `ultimate-reel-analysis` folder into `~/.agents/skills/` (on Windows, `%USERPROFILE%\.agents\skills\`). If a folder of that name already exists, keep it and compare versions before replacing it.
2. Start a new Codex chat and attach [the nine-second example recording](examples/export-demo.mp4).
3. Ask **“Use $ultimate-reel-analysis. Did this video actually get shared? Give the timestamps that decide it.”**

The example is synthetic. At about **0:00**, the export destination is the device. At **0:03**, the file is rendering. At **0:06**, the app reports a local save and shows **Draft · Unsent**. The overlay claims it was posted. The evidence establishes a local export, and the clip ends with sharing still pending.

To try a source search without a video, attach [the synthetic interview captions](examples/references.vtt) and ask **“Which paper and podcast are they referring to? Link each original you can identify and check the guest's interpretation.”** The skill [checks each reference separately](references/source-tracing.md).

<details>
<summary>Check the source search against this example answer</summary>

At 0:03.5 the guest names the Transformer, the WMT 2014 English-to-German task and a score of 28.4 BLEU. All three match [Vaswani and colleagues, *Attention Is All You Need*, Table 2](https://papers.nips.cc/paper/2017/file/3f5ee243547dee91fbd053c1c4a845aa-Paper.pdf#page=8). The guest incorrectly describes the score as a percentage of perfect sentences. [The original BLEU paper, sections 2.1–2.3](https://aclanthology.org/P02-1040.pdf) explains how the metric uses word and phrase matches with a length penalty.

At 0:08 the host mentions a podcast without naming a show, episode or speaker. The phrase “changed everything” is too generic to identify the recording. A longer quote or show name would help.

</details>

If you prefer Git, clone the tagged version into your personal skills directory.

```sh
git clone --branch v1.1.0 --depth 1 https://github.com/HarryBurd33/ultimate-reel-analysis.git ~/.agents/skills/ultimate-reel-analysis
```

The repository root is the skill. It also works when copied to a project's `.agents/skills/ultimate-reel-analysis/` folder.

## Questions to bring

| Ask | What you get |
| --- | --- |
| “Give me the gist in one sentence.” | The main idea and outcome, with a distinction between what was claimed and what was demonstrated. |
| “Extract the exact prompt, including text that scrolls off-screen.” | The visible wording in order, with missing or uncertain portions marked. |
| “Return CSV with time, tool, price and billing interval.” | The requested fields and format, preserving units and gaps. |
| “Find the full interview behind this clip.” | A direct source link, original timestamp when verifiable, and the evidence for the match or the remaining uncertainty. |
| “What does this reel demonstrate? I also have the creator's product page.” | A timeline and a direct answer. Screen text, post caption, heard words, transcript, and vendor claims stay attributable. |
| “How does the first shot set up the reveal?” | A reading of the opening, edit points, pacing, payoff, and call to action, with timestamps for the visible evidence. |
| “Does the free plan let me export this? Is there a free way to reproduce it?” | A current, sourced check of the last usable step, costs, licenses, quotas, and hardware or account assumptions. |
| “This link needs login. Here are three screenshots and a partial transcript.” | An answer from the supplied material, with missing moments and unverified words identified. |

## Local tools

Browser playback or supplied screenshots may be enough. The local helpers use Python 3.9+ and its standard library. Video processing also needs [FFmpeg and FFprobe](https://ffmpeg.org/download.html) on PATH. Run from the skill directory. Give each sampling pass a fresh output folder under an existing parent outside the skill.

```sh
python3 scripts/sample_reel.py examples/export-demo.mp4 --out ../reel-overview
python3 scripts/sample_reel.py examples/export-demo.mp4 --start 5.8 --end 6.3 --detail --out ../reel-detail
python3 scripts/read_transcript.py examples/references.vtt
python3 scripts/read_subtitles.py examples/export-demo.mp4 --list
```

- **Frames.** Open the preview sheets to see each sample with its frame number and decoded time in seconds. Check small details in the original JPEGs and pair them with `time_seconds` in `timeline.json`. Builds without working FFmpeg text and tile filters can still produce the individual frames and timeline. The optional `--detail` pass targets 10 frames per second for up to four seconds, with a longest edge of up to 2160 pixels. It skips scene detection. Sampling can miss a brief overlay.
- **Transcript files.** Read SRT, WebVTT, plain text, JSON segment arrays and supported TranscriptFetch exports. The JSON result retains timing where available and includes supplied speaker labels for WebVTT voices and JSON segments. The [partial VTT](examples/fragment.vtt) records an overlay from the demo. The interview exercise is separate.
- **Embedded subtitles.** The demo has no subtitle tracks. For a video with tracks, use `--list` to see language, codec and index. Then run `python3 scripts/read_subtitles.py "/path/to/clip.mp4" --stream 2` with the actual index. A single track is selected automatically. FFmpeg converts supported text tracks to timed cues. Conversion may drop formatting or voice annotations. Image-based subtitles and burned-in text require visual inspection.

The helpers work offline without API keys. They do not upload footage, sign into Instagram, run OCR or transcribe audio. Codex uses available playback and vision for visual content, and can use accessible audio or a transcript for speech. A private or unavailable post may require a recording, excerpt or screenshots. Tracing public sources online requires web access.

### Browser recordings without a duration header

Some browser recorders produce playable WebM files without a final duration header. If the sampler reports this, use FFmpeg to copy the original video and audio streams into a fresh local MKV, then sample it. This writes a second file without re-encoding. Use a temporary directory with enough space and keep the original recording.

```sh
ffmpeg -n -protocol_whitelist file -f matroska -i capture.webm -map 0:V:0 -map "0:a?" -c copy recovered.mkv
python3 scripts/sample_reel.py recovered.mkv --out recovered-frames
```

## Verification and credits

Run `python3 -m unittest discover -s tests -v`. Media integration cases require FFmpeg and FFprobe. The media and parser tests run offline.

We built on Reel Research, Instagram Reel to Script, Video Analyzer, and the TranscriptFetch Instagram Transcript skill. The combined work is licensed under GPL version 3. The attribution record identifies each contribution, the pinned upstream revision, the changes, and the original MIT notices. [Foundations and notices](ATTRIBUTION.md) · [License](LICENSE)
