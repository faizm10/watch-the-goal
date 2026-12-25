# Watch the Goal

[![CI](https://github.com/faizm10/watch-the-goal/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/faizm10/watch-the-goal/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/faizm10/watch-the-goal?sort=semver)](https://github.com/faizm10/watch-the-goal/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Runs locally](https://img.shields.io/badge/footage-stays%20local-2ea44f)](#captions-with-ai-optional)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)

Turn your Sunday pickup footage into one highlight reel, buildup included.

Drop in a whole match, a few phone clips, or both. Watch the Goal suggests the
moments worth keeping and says why ("crowd noise +14 dB for 2.5s"). You keep
or skip each one, nudge its start back to catch the assist, and export one MP4
for the group chat.

Everything runs on your machine: no account, no upload, no GPU. Your original
files are never modified.

**[Match replay](docs/REPLAY.md)** adds a local tactical viewer. Explore real
Metrica Sports tracking or analyse a full recording, check inferred events,
and ask a local analyst questions with replay links.

![Reviewing a suggested goal](docs/screenshot.png)

## Quickstart

You need Python 3.10+, [uv](https://docs.astral.sh/uv/) and FFmpeg.

```sh
brew install ffmpeg uv                                                      # macOS
sudo apt install ffmpeg && curl -LsSf https://astral.sh/uv/install.sh | sh  # Ubuntu / Debian
winget install Gyan.FFmpeg astral-sh.uv                                     # Windows
```

Then, from a clone of this repo:

```sh
uv run watch-the-goal                      # opens http://127.0.0.1:8765
uv run watch-the-goal ./worker-fc-vs-naanstop.mp4   # or open a recording straight away
```

Projects and exports live in `~/WatchTheGoal` (change it with `--workspace`).
Without uv: `pip install .` then `watch-the-goal`.

## Try match replay

Open **Match replay** from the editor or visit
[the replay room](http://127.0.0.1:8765/replay). **Open Metrica Game 1**
loads 90 seconds of real [Metrica Sports sample data](https://github.com/metrica-sports/sample-data)
(about 64 MB on first use, tracking only). Select a player, switch to
**Player heatmap** or ask **Who covered the most ground?** under Tactics.

Click a player on the pitch or camera view, or search **Players**. Choose
**Edit player** to save a profile. Use **Follow player** to see their trail,
**Full window** to review every tracked sample and **Player coach** for
timestamped feedback. Reuse the profile in another replay to compare
[performance history](http://127.0.0.1:8765/performance), reopen saved
plays and download a report. Each window has its own tracking coverage.

For local video, download a detector with
`uv run watch-the-goal models download rfdetr-nano`. Import an MP4 or MOV
and leave length blank for the whole match. For an existing upload, use
**Library → Process full match**. Install the optional local number reader
in Import or with `uv run watch-the-goal models download jersey-crnn`.
Search Players by jersey number. Inspect estimated readings and automatic
links before saving a profile. **Separate** reverses a mistaken link.
Open **Review** to align four video landmarks
with the pitch. Check inferred identities, mapping and event candidates
before relying on measurements. For optional Parquet export start with
`uv run --extra replay watch-the-goal`. Ollama is optional.

[Setup, assumptions, architecture and research](docs/REPLAY.md) ·
[Replay benchmarks](docs/BENCHMARKS.md#match-replay)

## How to use the reel editor

1. **Import.** Click **Add videos** to choose files or paste a file or folder
   path, or drop files anywhere on the page. MP4, MOV, M4V, MKV and WebM all work, including iPhone HEVC and
   portrait video. Long recordings are analysed (about a minute per hour of
   1080p) and get suggested moments; short clips go straight into the reel.
2. **Trim the match** (optional). Click **Trim match** on a recording and set
   kick-off, halftime and full time from the playhead. Everything outside is
   ignored and greyed out.
3. **Review.** Walk the suggestions with `J` / `L`, keep with `K`, skip with
   `X`. Drag a clip's edges, or press **⟵ 5s earlier** to catch the buildup.
   **+ Clip** adds a clip detection missed and asks what it was (Goal, Save,
   Near miss, Chance, Tackle, or No tag). `N` adds one untagged, `G` a goal.
4. **Tag** as you watch: `1` goal, `2` save, `3` near miss, `4` chance, `5`
   tackle, `0` not a highlight. Each tag explains what the detector measured
   there. **Re-tune** then adjusts the detector to agree with you
   and re-ranks the suggestions.
5. **Arrange.** Drag clips in the Reel panel, aim for 30–60 seconds, and press
   **Play**. Click a clip to trim it. Move and remove appear on the row.
   In the box under the reel, **Claude** or **ChatGPT** can do the same from a sentence
   ("start clip 2 two seconds later", "hold longer on the goal", "caption it 1-0 for Naanstp").
   The icon at the start of the box shows which one answers; click it to
   switch. A green underline means that login is already on this machine. Claude uses
   the Claude Code login. ChatGPT uses `codex login`. The footage stays here.
   Below the reel, **Suggestions** lists every moment not in it yet: **+** adds
   one, **All** adds them all. **Fill** keeps the
   strongest ones until the reel is about the length you pick (one **Undo**
   reverts either).
6. **Recap** (optional). **Recap** stays at the top of the reel.
   It adds an opening title, scoreboards, a caption on each clip
   (`GOAL · 47'`), fades and an end card. **Titles** edits them. **Write**
   drafts the words (see below).
7. **Export.** Pick Cut, Recap or Instagram at the top of the reel, **Style** and
   **Shape** from the dropdowns at the bottom, and click **Export**. The same button shows the progress, the reel
   downloads when it's done, and the button reads **Download** until you
   change something. Recap opens the title, captions and scores.

The volume slider and mute (`M`) sit next to the playback speed.

### Make a vertical reel

Choose **Instagram** in the Reel panel for 1080 × 1920 output. Select a
clip and click **Feature play** to make it the finish. Set a target of
12–90 seconds (default 32), then click **Build Reel**. The cut can be
shorter if there are few plays, or longer to respect your keeps and trims.
You can build again or use **Undo** to restore the previous cut.

Wide shots start fitted. Choose **Crop to fill** and enable **Pan** to
set the framing at each end. For wide clips up to 24 seconds, **Follow
subject** lets you pick a player or ball on the first frame. Unreliable
tracks leave the full shot in view.

**Details** sets the title over the opening action, captions, scores,
an end card and an optional local music path. Preview plays match audio.
The exported MP4 mixes in the music and lowers it under loud match sound.

### Compare clips

Open **Analytics** above the reel to see where the time goes. Hover or
focus a frame for its position and length. Filter by recording, tag or
decision, then select a frame or row to edit that clip. This view uses
only the current project and sends no usage data.

### Getting around a recording

| Key | Action |
| --- | --- |
| `Space` | play / pause |
| `J` / `L` | previous / next clip |
| `K` / `X` | keep / skip |
| `N` | new untagged clip at the playhead |
| `G` | goal at the playhead |
| `M` | mute / unmute |
| `1`–`5`, `0` | tag goal, save, near miss, chance, tackle; not a highlight |
| `[` / `]` | set start / end at the playhead |
| `Shift+←` / `Shift+→` | start 5 s earlier / end 5 s later |
| `←` / `→` | back / forward 2 s |
| `,` / `.` | one frame back / forward |
| `<` / `>` | slower / faster (0.5× to 4×) |
| `+` / `-` | zoom the timeline |
| `D` | live detection overlay |
| `Ctrl/⌘ Z` | undo |

You can also drag along a track to scrub (a frame preview follows the pointer),
zoom with Ctrl/⌘ + scroll or a pinch, and pan with Shift + scroll.

### Captions with AI (optional)

In the recap dialog, **Write** fills in the title, captions and end card.

- **Tags and detection** (the default) works offline from your tags, the
  detector's notes, the scoreboard and the match minute.
- **Claude or OpenAI** write it from the login already on this machine.
  Claude uses `claude auth login`. OpenAI uses `codex login` (ChatGPT) and
  that login's model. A key pasted in **Settings**, or `ANTHROPIC_API_KEY` /
  `OPENAI_API_KEY`, uses the API instead (`uv sync --extra ai`).
- **Gemini** writes it from a key pasted in **Settings** or `GEMINI_API_KEY`,
  after `uv sync --extra ai`.

**Settings → AI sign-ins** shows which of these are ready. **Sign in with
Claude** or **Sign in with ChatGPT** runs `claude auth login` or `codex login`
for you (it opens the browser).

Only text is sent (team names, score, minutes, tags and detector notes), never
footage or file names. A login and a pasted key stay in memory until you quit
and are never saved. Nothing changes until you click **Save recap**.

### Optional local extras

Open **Settings** to download a small player detector (YOLOX or RF-DETR Nano,
one click) or to turn on AI review by a vision model you run locally with
[Ollama](https://ollama.com). Both stay on your machine. For a fixed camera,
**Mark goals** so movement in each goal mouth counts as evidence too; with a
detector on, the app then also follows the ball into that goal and tags the
moments where it goes in as goals.

## How detection works

FFmpeg reads each recording once and measures loudness and motion. A moment is
suggested when it hears sustained crowd noise, sees movement in a marked goal,
sees play stop after a burst of action, or, on an auto-panning camera like
Veo, sees the camera follow play to one end. Each clip starts about 10 s early
to keep the buildup, and runs 5 to 15 s. The few strongest start 18 s
early and run up to 25 s.

Real-world recall is still unmeasured, so expect to add some clips yourself.
See [docs/DETECTION.md](docs/DETECTION.md) for the details and
[docs/BENCHMARKS.md](docs/BENCHMARKS.md) for the numbers. Labelled matches are
very welcome.

## Known limitations

- Suggestions come from sound and motion. The optional detector finds people,
  not the ball. Quiet goals are easy to miss; indoor domes and people walking
  past the lens cause false alarms.
- AI review is slow (about a minute per suggestion) and often wrong on distant
  footage. Treat it as a second opinion. When it sees players celebrate it
  marks the suggestion a likely goal; it can miss a celebration, but in
  testing it never saw one that wasn't there.
- Multiple files are separate recordings; there's no automatic syncing.
- Dropped files are copied into the workspace. For big match files, paste the
  path instead so it's read in place.
- Export re-encodes on the CPU (about 10× realtime for 1080p on an M-series Mac).

## Command line

```sh
watch-the-goal [VIDEOS_OR_FOLDERS...] [--workspace DIR] [--port 8765] [--no-browser]
watch-the-goal detect match.mp4 [--goal x,y,w,h ...] [--detector none|yolox|rfdetr-nano] [--review]
watch-the-goal models [list | download yolox rfdetr-nano]
```

## Development

```sh
uv sync
uv run pytest -q
```

Tests build their own small videos with FFmpeg. CI also renders a synthetic
demo match (`scripts/make_demo.py`, see [demo/README.md](demo/README.md)) and
drives the real UI in a browser (`scripts/e2e_ui.py`). See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Community

- Found a bug or have an idea? [Open an issue](https://github.com/faizm10/watch-the-goal/issues/new/choose).
- Security problem? Please report it privately, see [SECURITY.md](SECURITY.md).
- What changed in each release: [CHANGELOG.md](CHANGELOG.md).
- Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

[MIT](LICENSE). Third-party packages and models are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
