# Ultimate Reel Analysis

A Codex skill for checking what a short video actually shows. Give it an Instagram Reel or a recording and a question. It can reconstruct the sequence, explain how an edit works, check a product claim against primary sources, or find out whether a supposedly free workflow gets you all the way to a usable result.

## Try it in one minute

1. Download [the installable ZIP](https://github.com/HarryBurd33/ultimate-reel-analysis/releases/latest/download/ultimate-reel-analysis.zip). Extract the `ultimate-reel-analysis` folder into `~/.agents/skills/` (on Windows, `%USERPROFILE%\.agents\skills\`). If a folder of that name already exists, keep it and compare versions before replacing it.
2. Start a new Codex chat and attach [the nine-second example recording](examples/export-demo.mp4).
3. Ask: **“Use $ultimate-reel-analysis. Did this video actually get shared? Give the timestamps that decide it.”**

The example is synthetic. At about **0:00**, the export destination is the device. At **0:03**, the file is rendering. At **0:06**, the app reports a local save and shows **Draft · Unsent**. The overlay claims it was posted. The evidence establishes a local export, and the clip ends with sharing still pending.

Prefer Git? Clone the tagged version into your personal skills directory:

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/HarryBurd33/ultimate-reel-analysis.git ~/.agents/skills/ultimate-reel-analysis
```

The repository root is the skill. It also works when copied to a project's `.agents/skills/ultimate-reel-analysis/` folder.

## Questions to bring

| Ask | What you get |
| --- | --- |
| “What does this reel demonstrate? I also have the creator's product page.” | A timeline and a direct answer. Screen text, post caption, heard words, transcript, and vendor claims stay attributable. |
| “How does the first shot set up the reveal?” | A reading of the opening, edit points, pacing, payoff, and call to action, with timestamps for the visible evidence. |
| “Does the free plan let me export this? Is there a free way to reproduce it?” | A current, sourced check of the last usable step, costs, licenses, quotas, and hardware or account assumptions. |
| “This link needs login. Here are three screenshots and a partial transcript.” | An answer from the supplied material, with missing moments and unverified words identified. |

## Local tools

Browser playback or supplied screenshots can be enough. For a repeatable local pass, the skill includes two Python 3.9+ standard-library scripts. Run these commands from the repository or installed skill folder:

```sh
python3 scripts/sample_reel.py examples/export-demo.mp4 --out export-frames
python3 scripts/read_transcript.py examples/fragment.vtt
```

The sampler requires [FFmpeg and FFprobe](https://ffmpeg.org/download.html) on your PATH and a **new** output directory. It writes JPEG frames and a JSON timeline. Open the images to see what happened. Choose a disposable working directory for private footage. The transcript reader needs only Python. It accepts local SRT, WebVTT, text, and supported JSON exports, including TranscriptFetch responses. Its output contains the supplied words and available timing. The example VTT is a deliberately partial, typed record of a screen overlay.

Neither script requires an API key. They do not upload footage, sign into Instagram, or buy transcription. The host's normal browsing, playback, and model-access requirements still apply. An audio track can be present even if the host cannot let the model listen. In that case the skill can identify the track or use an attributed transcript, while leaving the spoken wording unverified.

### Browser recordings without a duration header

Some browser recorders produce playable WebM files without a final duration header. If the sampler reports this, use FFmpeg to copy the original video and audio streams into a fresh local MKV, then sample it. This writes a second file without re-encoding. Use a temporary directory with enough space and keep the original recording.

```sh
ffmpeg -n -protocol_whitelist file -f matroska -i capture.webm -map 0:V:0 -map "0:a?" -c copy recovered.mkv
python3 scripts/sample_reel.py recovered.mkv --out recovered-frames
```

## Verification and credits

Run `python3 -m unittest discover -s tests -v`. Media integration cases require FFmpeg and FFprobe. The synthetic example and the tests can be used offline.

We built on Reel Research, Instagram Reel to Script, Video Analyzer, and the TranscriptFetch Instagram Transcript skill. The combined work is licensed under GPL version 3. The attribution record identifies each contribution, the pinned upstream revision, the changes, and the original MIT notices. [Foundations and notices](ATTRIBUTION.md) · [License](LICENSE)
