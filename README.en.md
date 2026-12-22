# clipagent — AI Video Clipping Agent

[![CI](https://github.com/oussamakaddech/video-clip-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/oussamakaddech/video-clip-agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/oussamakaddech/video-clip-agent?color=ff2e88&label=release)](https://github.com/oussamakaddech/video-clip-agent/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

[Version française du README](README.md)

**clipagent** turns a **long video** (Kick, YouTube or Twitch VOD, or a local
file) into **vertical 9:16 short clips** with burned-in subtitles, TikTok
hooks, streamer facecam and karaoke captions — ready for **TikTok**,
**YouTube Shorts** and **Instagram Reels**.

## Highlights

- **Browser mode without downloading the VOD**: Playwright drives Edge/Chrome,
  samples a storyboard, reads the Kick chat replay, captures only candidate
  audio windows and renders only selected clips. A 3-hour VOD costs a few tens
  of MB instead of gigabytes.
- **The LLM proposes, the code decides**: duration bounds, sentence snapping,
  overlap removal, hook anchoring and topic diversity live in pure, tested
  Python (`clipagent/selection.py`).
- **Works without an API key**: narrative selection (TextTiling, ported from
  ClipsAI) then heuristic fallback. The pipeline never fails because of the LLM.
- **Multiple LLM providers**: OpenAI, NVIDIA NIM, Ollama, vLLM, Together, Groq
  (any OpenAI-compatible endpoint). Automatic model benchmarking:
  `clipagent pick-model --provider nvidia --set-default`.
- **Local transcription**: faster-whisper (CPU or GPU) with optional word
  timestamps and VAD.
- **Visual styles**: `default`, `tiktok`, `hype`, `podcast`, `clean`, `reels`,
  `arabic` (RTL via libass), `streamer` (facecam layout).
- **FFmpeg rendering**: 1080×1920, h264 CRF 18, loudnorm audio, sharpening,
  TikTok hooks, karaoke subtitles, best-of concatenation.
- **FastAPI web UI**: 3-step wizard, live SSE progress, persistent job history,
  style comparator, inline title/hook editing, advanced settings, light/dark
  theme.
- **GTA 6 & viral Shorts toolkit**: moment scoring, `fill` / `blur` / `facecam`
  layouts, scripted voice-over Shorts, word-by-word lyric edits, beat-synced
  hype edits and illustrated story Shorts.
- **YouTube automation**: channel audit, 2026 SEO audit (`seo-audit`,
  `update-seo`), viral trend discovery, OAuth upload queue and US prime-time
  scheduling (`America/New_York`).

## Quick start

Requirements: **Python 3.10+** and **FFmpeg** (or `imageio-ffmpeg`, detected
automatically).

```powershell
git clone https://github.com/oussamakaddech/video-clip-agent.git
cd video-clip-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Optional API key (without it: narrative / heuristic selection)
Copy-Item .env.example .env

# Analyze a VOD directly in Edge/Chrome (no full download)
clipagent browse --url "https://kick.com/<channel>/videos/<id>" --output output_kick

# Or clip a local file + transcript
clipagent run --video .\video.mp4 --transcript .\video.srt --output output --style tiktok

# Web UI + REST API on http://127.0.0.1:8765
clipagent-server
```

## Pipeline

```
VOD / local file
  → collect (browser storyboard + chat, targeted yt-dlp download, or local file)
  → local Whisper transcription
  → highlight selection (LLM · narrative · heuristic · visual)
  → pure validation (bounds, duration, overlap, diversity, hook anchoring)
  → FFmpeg render (1080×1920, subtitles, hook, facecam, karaoke)
  → report (clips_plan.json / clips_plan.md, thumbnails, best-of.mp4)
```

## Outputs (`output/`)

| File | Content |
|---|---|
| `clips_plan.json` | machine-readable plan (bounds, titles, scores, paths) |
| `clips_plan.md` | human-readable report with each clip justification |
| `<video>_01_<title>.mp4` | vertical 1080×1920 subtitled clip |
| `<video>_01.jpg` | cover thumbnail |
| `<video>_best_of.mp4` | concatenation of all clips |

## Documentation

- [French README](README.md) — complete documentation: CLI, API, styles,
  facecam, providers, GTA 6 toolkit, YouTube automation, FAQ.
- [Step-by-step guide](GUIDE_ETAPES.md) (French)
- [`docs/`](docs/) — architecture notes, GTA 6 style, ClipsAI analysis
- [`CHANGELOG.md`](CHANGELOG.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) ·
  [`SECURITY.md`](SECURITY.md)

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest      # 402 tests, no network or external binary needed
```

## License

MIT — see [LICENSE](LICENSE). Copyright © 2026 Oussama Kaddech.
