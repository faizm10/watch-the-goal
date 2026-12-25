# Watch the Goal — project briefing

Self-contained description of the repository so it can be pasted into another
chat, issue, or design doc. Version **0.1.0** (beta). License **MIT**.
Homepage: https://github.com/faizm10/watch-the-goal

---

## What it is

Watch the Goal turns Sunday pickup soccer footage into one highlight reel,
buildup included. **Match replay** adds a separate local tactical viewer at
`/replay` for full match videos, excerpts and open Metrica Sports tracking.

You drop in a whole match, a few phone clips, or both. The app suggests
moments worth keeping and says why in plain language ("crowd noise +14 dB
for 2.5s"). You keep or skip each one, nudge the start back to catch the
assist, arrange a 30–60 second reel, and export one MP4 for the group chat.

Everything runs on the machine: no account, no upload of footage, no GPU.
Original files are never modified. Files imported by path are read in place.
Files dropped into the browser are copied into the workspace.

Short clips (2 minutes or less) skip detection and go straight into the reel.
Long recordings are analysed (about a minute per hour of 1080p) and get
suggested moments.

---

## Who it is for

Amateur players, coaches and the person who films the match. The local editor
and replay room have separate jobs, workspaces within the project and controls. Suggestions
are candidates the user accepts. The detector does not invent a confidence
score, because it has no calibrated way to produce one.

---

## How a person uses it

1. **Import.** **Add videos** opens a small menu: choose files, or paste a
   file or folder path. Dropping files anywhere on the page works too. MP4,
   MOV, M4V, MKV and WebM, including iPhone HEVC and portrait video.
2. **Trim the match** (optional). Set kick-off, halftime and full time from
   the playhead. Everything outside is ignored and greyed out.
3. **Review.** Walk suggestions with `J` / `L`, keep with `K`, skip with `X`.
   Drag a clip's edges, or press **⟵ 5s earlier** to catch the buildup.
   **+ Clip** adds a clip detection missed and asks what it is: Goal, Save,
   Near miss, Chance, Tackle, or No tag. A tagged one is saved as your call
   (inside an existing clip, that clip gets the call). `N` adds an untagged
   one, `G` a goal. The reel's **+** opens the same menu. Selecting a clip no
   longer opens the measurement note; **Why?** on the clip does.
4. **Tag** as you watch: `1` goal, `2` save, `3` near miss, `4` chance,
   `5` tackle, `0` not a highlight. **Re-tune** adjusts the
   detector for that recording only and re-ranks suggestions.
5. **Arrange.** Drag clips in the Reel panel. Aim for 30–60 seconds.
   **Play** runs the sequence. Each clip has **✎** to trim and **✕**
   to take it out. **Suggestions** lists moments not in the reel yet: **+**
   adds one, **All** adds them all. **Fill** keeps the strongest ones until
   the reel is about 45, 60 or 90 seconds (or every suggestion). One **Undo**
   reverts either.
6. **Recap.** The **Recap** card at the top of the reel is always on screen.
   It adds an opening title, scoreboards, a caption on each clip
   (`GOAL · 47'`), fades between clips, and an end card. **Titles** edits
   them. **Write** drafts the words (offline from tags and detection, or
   optionally Claude, OpenAI or Gemini). **Cut** is the footage on its own.
7. **Instagram** is a third choice beside Cut and Recap. Choose **Feature play**
   on a clip to make it the finish. Set a target (12–90 seconds, initially 32)
   and **Build Reel**. The builder uses ranked suggestions and automatically
   included phones. It normally fits up to four plays, with a short opening
   when there is room and the strongest goal or featured play last. It can
   finish early. Explicit keeps, skips, removals, trims and edited effects
   take priority over the duration and clip count. Rebuild uses the original
   windows of automatic cuts. **Undo** restores the previous cut in one step.
   **Details** edits the words, scores and optional local music.
8. **Analytics** opens a clickable filmstrip of the cut in playback order.
   It shows source time, rendered time and time added by cards or effects.
   Filter the clip list by recording, decision and tag to compare lengths,
   totals and averages. Select a frame or row to edit the clip. Your calls
   and walkthrough answers take precedence over detected tags. All counts
   come from the open project in the browser.
9. **Export.** Pick **Style** (Off, Cinema, Hype) and **Shape** (Auto, 16:9,
   9:16, 1:1) from the two dropdowns under the reel. Instagram locks 9:16. One
   button does it all: **Export** shows its progress while rendering, the
   file downloads by itself when done, and the button then reads
   **Download 3m 18s** until the clips, style, shape or recap change, when it
   becomes **Export** again.

The transport has a volume slider and a mute button (`M`). The level and
mute are remembered in this browser.

### Match replay

Open **Match replay** from the editor. **Open Metrica Game 1** downloads two
checksum-pinned Metrica Sports CSVs on request (about 64 MB, cached) and shows
90 s at 25 Hz without footage. **Import** accepts MP4/MOV/M4V or a Metrica
time range. Blank length processes through the end. Uploads need room for
two copies plus 1 GiB. Choose **Library → Process full match** to reuse a
short job's original upload in a separate replay. Replay video needs
RF-DETR Nano or YOLOX-S. Detection runs at 5 Hz through ten minutes and
2 Hz for longer jobs. Full Metrica imports and ranges over ten minutes
sample the provider feed at 5 Hz. Other Metrica ranges use 25 Hz.

Install the optional local number reader in Import or with
`uv run watch-the-goal models download jersey-crnn`. The app enables it
when installed. Search Players for `#14` or another number. A question mark
flags an estimate on the pitch, footage and roster. The displayed vote
count includes matching readings across linked fragments. Gold on the
timeline shows the selected player's observed spans and diamonds filter
to their events. Jump to the reading, inspect automatic links and use
**Separate** in Review to reverse a mistaken match. Reviewed profile numbers
take precedence. Estimates never link profiles between recordings.
**Library** lists progress, failures, Cancel and Resume. **Review** maps four
video/pitch point pairs to 105 × 68 m (the header button reads
**Review & correct**, then **Done reviewing**), with optional short optical-flow
propagation. An isolated green quadrilateral can propose corners for review.
Until calibrated, a video shows image tracks only.

Space plays or pauses, arrows step samples (the play and step buttons show
these shortcuts on hover). Select a track, scrub the
possession ribbon, change speed or view trails, player/team heatmaps, mean
pass links, nearest-player territory, pressure and options, or outfield
shape. The side panel shows position, speed, distance, sprints, width,
depth, footprint, defensive line and depth bands, with Home and Away
labels on the possession split. **Events** seeks to,
confirms or rejects estimates. **Review** can also add an event, change
team/role, swap IDs forward within a shot, reposition a point, mark it
missing or undo an edit. Export HTML, JSON, optional Parquet or a ±5 s
preview excerpt.

The four tabs are **Overview**, **Players**, **Tactics** and **Events**.
Click a player on the pitch or video, or search the roster. **Edit player**
creates or links a workspace profile with a name, shirt number, position,
team and optional match date. **Follow player** highlights the track and
trail with optional dimming. **Correct** opens Review. Preview and reconnect
a non-overlapping, unlinked fragment or swap IDs for a switch. Undo reverses
the latest change. No distance is inferred across gaps or fragment joins.

Tracked time, distance, speed, sprints, personal heatmap, pitch thirds and
reviewed or estimated involvement follow the playhead. **Full window**
seeks to the end. Touch counts require manual tags. Pass rates use only
reviewed outcomes. Jump between moments, save a play or run a highlight sequence
from saves, confirmed events and sustained sprints. **Player coach** uses
only the selected player's evidence through the chosen sample. Questions
about performance, spacing, offering support, off-ball runs, losses,
defending and training return replay links when evidence exists.

**Performance** at `/performance` shows linked windows with heatmaps, saved
plays, tactical review and position filters. Distance and sprint rates use
valid movement time. Availability uses observed teammate control with
opposition visible. Coverage stays visible. No summing overlapping windows
or projecting to a full game. With no saved players it lists the three
steps to save a profile from Match replay. Download an HTML report for the current
player through the playhead or for the filtered history.

**Tactics** runs a single structured query with evidence links. Offline
rules or optional loopback Ollama (`WTG_ANALYST_MODEL`, default
`qwen3.5:4b`) select tools. Only the question and schema reach the model.
Python computes answers for possession, movement, pressure, passing options,
team width, defensive gaps, overloads and events. “Our” means Home. Scope
is the current window. Causes and full-half summaries are unsupported.

### Keyboard

| Key | Action |
| --- | --- |
| `Space` | play / pause |
| `J` / `L` | previous / next clip |
| `K` / `X` | keep / skip |
| `N` | new untagged clip at the playhead |
| `1`–`5`, `0` | tag goal, save, near miss, chance, tackle; not a highlight |
| `[` / `]` | set start / end at the playhead |
| `Shift+←` / `Shift+→` | start 5 s earlier / end 5 s later |
| `←` / `→` | back / forward 2 s |
| `,` / `.` | one frame back / forward |
| `<` / `>` | slower / faster (0.5× to 4×) |
| `+` / `-` | zoom the timeline |
| `G` | goal at the playhead (adds a clip if needed) |
| `M` | mute / unmute |
| `D` | live detection overlay |
| `Ctrl/⌘ Z` | undo |

You can drag along a track to scrub (a frame preview follows the pointer),
zoom with Ctrl/⌘ + scroll or a pinch, and pan with Shift + scroll.

### Captions with AI (optional)

In the recap dialog, **Write** fills in the title, captions and end card.

- **Tags and detection** (the default) works offline from tags, detector
  notes, the scoreboard and the match minute.
- **Claude or OpenAI** write it from the login already on this machine.
  Claude uses a Claude Code sign-in (`claude auth login`). OpenAI uses a
  Codex sign-in with ChatGPT (`codex login`) and that login's model when the
  model field is left blank. A key pasted in **Settings**, or
  `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`, selects the API instead. The API
  path needs `uv sync --extra ai`.
- **Gemini** writes it from a key pasted in **Settings** or `GEMINI_API_KEY` /
  `GOOGLE_API_KEY`, after `uv sync --extra ai`.

If the chosen provider isn't set up, the dialog says so and links to
Settings. Only text is sent (team names, score, minutes, tags and detector
notes), never footage or file names. A login token and a pasted key stay in
memory until quit and are never saved in the project. Nothing changes until
**Save recap**.

### Settings

**Settings** (top right; a green dot means an AI is ready) holds:

- **AI sign-ins**: Claude, ChatGPT and Gemini, each with its state (signed in
  with your login, using a pasted key, using an environment variable, or not
  set up). **Sign in with Claude** / **Sign in with ChatGPT** starts
  `claude auth login` or `codex login` in the background; it opens the
  browser, and the row turns green when the login lands (checked every few
  seconds for two minutes, or **Check again**). If the CLI isn't installed it
  says which command to run. A key field per provider holds a key in memory
  for this session (**Forget key** drops it).
- **Player detector** and **AI review** (below).
- **New project** (click twice).

### Editing with Claude or ChatGPT

In the box under the reel, say what to change: trim a clip, move or
lengthen the hold, drop a clip, keep a suggestion, or switch to Cinema or
Hype. The small icon at the start of the box shows who answers (Claude or
ChatGPT); click it to switch. A green underline means that one is ready on
this machine. The same sign-in as the captions is used, and a key pasted in
Settings is used instead.

The model sees the clip list (times, tags, the detector's note, and where
the hold is). It does not see footage, frames, or file names. The reply is
applied immediately and saved in the project, so the next export holds the
same frame. **Undo** steps back one of those changes.

Default API models in code (`watch_the_goal/writer.py`): Claude
`claude-opus-5-5`, OpenAI `gpt-5.5`, Gemini `gemini-flash-latest`. A ChatGPT
login uses the model from `~/.codex/config.toml` instead of `gpt-5.5`, which
that login cannot call. Character limits: title 64, caption 60, end card 64.

### Optional local extras

**Settings** can download a small player detector (YOLOX-S or RF-DETR Nano,
one click) or turn on AI review by a vision model run locally with
[Ollama](https://ollama.com). Both stay on the machine. For a fixed camera,
**Mark goals** so movement in each goal mouth counts as evidence too. With a
detector on and a goal marked, the app also follows the ball into that goal
(see **Ball into the goal**).

---

## Stack

| Piece | Choice |
| --- | --- |
| Language | Python 3.10+ (classifiers through 3.13) |
| Package | `watch-the-goal` 0.1.0, hatchling, entry point `watch_the_goal.cli:main` |
| Runtime deps | numpy, opencv-python-headless, pillow |
| Media | FFmpeg and ffprobe on PATH (required) |
| Web UI | stdlib `ThreadingHTTPServer`, vanilla JS and Canvas, editor and replay pages, no build step |
| Tests | pytest; Playwright in the `e2e` dependency group |
| Optional replay | extra `replay` adds PyArrow for Parquet export |
| Optional AI captions | extra `ai`: anthropic, openai, google-genai |
| Install | `uv` preferred; `pip install .` also works |

Dev server: `uv run watch-the-goal` opens http://127.0.0.1:8765.
Projects and exports live in `~/WatchTheGoal` (override with `--workspace`).
Set `WTG_DEBUG=1` to log HTTP requests and full tracebacks from background jobs.

---

## Repository layout

```
watch_the_goal/          the package
  cli.py                 watch-the-goal / detect / models
  app.py                 services shared by the server and CLI; jobs
  server.py              JSON API, static files, Range for <video>
  project.py             sources, clips, reel order; project.json
  story.py               opening, supporting plays and finish for Instagram
  jobs.py                background work with pollable progress
  media.py               ffprobe/ffmpeg: probe, frame grab, preview proxy
  signals.py             loudness, motion, goal-box motion, camera pan
  detect.py              events → moments → rank (pure numpy)
  director.py            edit plan from the anchor, goal box, tag and frame rate
  pipeline.py            one recording: signals → candidates → optional detector
  coach.py               explain, re-tune, resemble, from the user's calls
  review.py              optional Ollama vision review
  writer.py              recap text, offline or Claude/OpenAI/Gemini
  chat.py                Claude or ChatGPT edits the reel from a text list of clips
  recap.py               PNG title, scoreboard, caption, end-card artwork
  export.py              per-clip normalise, optional directed render, recap overlays, concat to MP4
  vision/                detectors, player evidence, ball into goal, subject framing, model downloads
  replay/                local queue, Metrica, camera, extraction, tracking, analytics, players, analyst and API
  static/                editor, replay and performance pages, pitch.js, players.js, player-metrics.js, JS and CSS
tests/                   pytest; fixtures are tiny videos built with FFmpeg
scripts/                 demo render, eval, labelling, Playwright e2e
docs/                    DETECTION.md, DIRECTOR.md, BENCHMARKS.md, screenshot
demo/                    generated footage (git-ignored) and labels
.github/workflows/       ci.yml, release.yml
.agents/skills/          agent skills (mirrored in .claude/skills/)
```

---

## Architecture

One process. The CLI builds an `App`, which owns a `Project` and a
`JobRunner`, then serves HTTP.

```
browser (static/app.js)
    │  JSON + video Range + JPEG frames
    ▼
server.py  ──►  app.py  ──►  project.py  (project.json)
                  │
                  ├── jobs.py          analysis, preview, export, review, retune
                  ├── pipeline.py
                  │     ├── signals.py     ffmpeg decode, streamed, not held whole
                  │     ├── detect.py      numpy only
                  │     └── vision/        optional person boxes
                  ├── coach.py             per-recording learning from tags
                  ├── review.py            optional Ollama (loopback only)
                  ├── writer.py            caption draft
                  └── export.py            ffmpeg re-encode + concat
```

The server also owns a single replay worker. It replaces per-job manifests
atomically. Compatible full H.264 uploads are remuxed, other sources use
a 25 fps preview. Atomic detection batches cover ten seconds for recordings
over 150 s and one second otherwise. OCR readings are cached per batch.
Resume after restart is explicit. Replay v1 JSON contains source/model hashes,
fps, segment directions, roster, sparse timestamped points, and reversible
edits. Profile links, match-specific labels and bookmarks are derived from
the job edit log. New video detections include normalized body boxes,
optional raw digit scores and fragment provenance. Roster OCR votes and
automatic links include evidence frames and the original fragment records.
Video u/v are normalized camera coordinates. Pitch x/y are metres
from top left. Confidence is a detector score or null. Missing IDs are
absent. Provider observations have unspecified visibility. Reviewed positions
count, interpolated balls do not. The ball is looked for in the whole frame
and three close-up crops, then `replay/ball.py` drops flat shapes and candidates that stay
put on the ground or on screen for 5 s and picks the strongest that is left.
If a replay's `preview.mp4` is gone, the page says so and plays the tracks
without it; importing the recording again makes a new replay. See [replay research and contract](docs/REPLAY.md).

Ground rules the code is written to:

- Never modify source footage.
- Suggestions carry reasons, not confidence scores.
- No footage in git. Fixtures are generated (`tests/conftest.py`,
  `scripts/make_demo.py`).
- No accounts, telemetry, or GPU on the default path.
- Optional means optional. Analysis works with no model downloaded and no
  reviewer running. Failures fall back to the baseline and say why. The
  user's edits always win over automatic suggestions.
- New dependencies, checkpoints, or borrowed text go in
  `THIRD_PARTY_NOTICES.md`.

---

## Workspace on disk

```
<workspace>/project.json    state
<workspace>/media/          copies of files dropped into the browser
<workspace>/cache/          preview proxies and signal caches
<workspace>/exports/        rendered reels
<workspace>/replays/        cached Home.csv and Away.csv
  <id>/                     job.json with edits and profile index, tracks.json, optional source.mp4,
                            preview.mp4, samples-<rate>hz/ and numbers/ (independent of editor reset)
```

Default workspace: `~/WatchTheGoal`.

`project.json` snapshot:

- `sources[]` — imported recordings
- `clips[]` and `order[]` — clips in reel order
- `exports[]` — finished MP4s
- `settings` — template, title, end card, music path, featured clip ID, layout, style (`none`, `cinematic`, `hype`), detector, AI review config

A **source**:

| Field | Meaning |
| --- | --- |
| `id` | `src_` + 8 hex chars |
| `name`, `path`, `copied` | display name; absolute path; true if copied into `media/` |
| `kind` | `long` if duration > 120 s, else `short` |
| `info` | probe: duration, size, fps, rotation, has_audio, browser_safe, … |
| `goal_areas` | up to 4 boxes, each `{x,y,w,h}` as fractions of the frame |
| `calls` | user tags: goal, save, near_miss, chance, tackle, other |
| `feedback` | walkthrough answers: those calls, plus shot, buildup, foul and assist. Also written to `feedback.md` in the workspace. |
| `tuning` | learned thresholds, or null for defaults |
| `play` | `{start, end, break: [a,b] \| null}` match window, or null for the whole file |
| `analysis` | pending / running / done / interrupted / error |
| `preview` | `original`, `proxy`, or `pending` |
| `scoreboard` | optional `{home, away, score}` for recap |

A **clip**:

| Field | Meaning |
| --- | --- |
| `id` | `clip_` + 8 hex chars |
| `source_id`, `start`, `end` | which file and the window in seconds |
| `status` | `candidate`, `kept`, or `skipped` |
| `origin` | `detected`, `short-clip`, or manual |
| `reasons` | plain-language evidence |
| `tags` | why it was suggested: `shot`, `chance`, `buildup`, and `goal` only after a celebration review. Missing on clips from before this field; filled in when the project opens. |
| `anchor` | the "finish" time detection used, or null |
| `edited` | true once the user trims it (then auto-shortening leaves it alone) |
| `suggested_trim` | optional AI-proposed longer window |
| `rank` | 1 = strongest suggestion in that recording |
| `review` | AI verdict, or null |
| `caption`, `crop`, `crop_end` | caption and optional horizontal framing positions from 0 to 1. A null crop fits the shot. Instagram uses the endpoint for a pan. |
| `selection_edited`, `story_original` | explicit status choice and original start/end for automatic story cuts. Optional on older projects. |
| `plan` | optional edit plan `{style, effects, edited_effects}`. Missing on old projects. An effect is `{id, type, reason, edited, on, ...}` with times in seconds from the clip start. Types: `speed`, `freeze`, `zoom`, `text`. |

Undo keeps up to 60 snapshots. Importing the same path twice is a no-op.
A trimmed match must be at least 60 seconds. Halftime must sit strictly
inside kick-off and full time. Auto-fill may overshoot its target by 1.25×
rather than stop short. Target reel length the UI aims at by hand is 30–60 s.

---

## Detection

Replay uses separate rules from highlight detection. Short image tracks
use position, camera motion, velocity, height and clothing colour with a lost
buffer and cut resets. A partial digit match needs close spatial and
clothing agreement and cannot replace a longer reading. Similar kits and repeated matching jersey digits can
reconnect disjoint fragments across shots. Appearance and position alone
can reconnect short gaps within one shot. Number readings use a local OpenCV
CRNN on contrasting torso components. Checkpoint files contain private crops.
Two shirt clusters estimate teams. Keeper and referee suggestions are
heuristic. Possession uses proximity within 2 m. The event log estimates
passes, turnovers, interceptions, pressure, progressive carries, counters,
defensive transitions, chances, shots and possible goals. Reviewers confirm
goals. Distance excludes gaps and speeds over 12 m/s. On an M4 CPU, a
seven-second local test processed 35 samples in 4.50 s with RF-DETR Nano
and 3.13 s with YOLOX-S. A separate 57 min 30 s upload produced 6,900
samples at 2 Hz, with 618 number-and-kit links and 1,339 short appearance
links. These are unvalidated associations. See
[replay benchmarks](docs/BENCHMARKS.md#match-replay).

Full write-up: `docs/DETECTION.md`. Numbers: `docs/BENCHMARKS.md`.
Code: `signals.py` (time series), `detect.py` (pure numpy), `pipeline.py`
(one recording), `review.py` (optional AI), `coach.py` (user calls).

### Signals

Decoded once, streamed, never held whole. A 51-minute 1080p phone recording
is about 45 s on an M-series Mac.

| Signal | How | Rate |
| --- | --- | --- |
| Loudness | mono 8 kHz, RMS in dBFS | every 0.25 s |
| Motion | frames scaled to 192 px on the long side, greyscale; share of pixels whose brightness changed by more than 14 levels | 5 / s |
| Goal-area motion | the same, inside each goal box the user drew | 5 / s |
| Camera pan | horizontal shift of the band 12–42% down the frame, phase correlation | 5 / s |

Analysis grid in `detect.py` is 0.5 s. Each signal is compared to a rolling
median over 60 s, scaled by MAD, so a loud dome and a quiet park are judged
against themselves.

### Events

- **Crowd noise**: more than 3.5 robust deviations and 6 dB above local
  level, sustained at least 0.75 s.
- **Motion near a marked goal**: more than 3.5 deviations and at least 2%
  more of the box, for at least 1 s.
- **Play stopped after a burst**: average motion over the next 10 s drops
  below 60% of the previous 8 s, after a busier-than-usual spell. Mostly
  supports other evidence.
- **Camera followed play to one end**: for auto-panning cameras (Veo, Trace,
  Pixellot). Direction is the cumulative pan. Over 3 minutes the sweep runs
  from the 5th to the 95th percentile; the middle is 0. "At an end" is past
  75% of the way to either side, held at least 3 s while motion is at least
  0.9× the median. A camera that sweeps less than 0.15 frame widths (phone
  or tripod) never triggers this.

### Moments

1. Crowd noise and goal-box motion start moments. A stoppage only adds to
   one, except when there is no audio, no goal boxes and a fixed camera.
   A spell at one end joins the moment it led to if it ended between 4 s
   before and 14 s after that moment's noise. On its own, a spell at one
   end starts a moment only if play stopped right after.
2. Events within 6 s are one moment.
3. The finish time is the goal-box motion if any, otherwise half a second
   before the loudest reaction.
4. With goal boxes marked, noise that has neither goal-box motion nor a
   stoppage is dropped (usually an argument).
5. The clip runs from **10 s before** the moment to **4 s or more after**,
   depending on the reaction. If play is still surging at the 10 s mark
   (smoothed motion ≥ 1.3× the recording median), the start walks back to
   where the surge began, at most 11 s before the moment. Every suggested
   clip is **5 to 15 s**. Past 15 s the reaction is cut first, then buildup
   beyond 10 s. The few strongest moments (strength 5 or more, and among the
   strongest 10% of the cap or the top 3) get **18 s before** and run up to
   **25 s**. Overlapping moments merge only if the result stays within the
   limit; otherwise the later one starts where the first ends.
6. Ordered by strength (how many kinds of evidence agree, and how strongly).
   With a player detector, the strongest 3× as many as will be kept are
   re-checked.
7. At most one suggestion per 90 s of footage (minimum 4) is kept and
   numbered by rank. Overlapping clips from the same recording merge,
   keeping the better rank and both sets of reasons.

Constants in `detect.py`: `PRE_ROLL = 10`, `POST_ROLL = 4`, `MIN_CLIP = 5`,
`MAX_CLIP = 15`, `STRONG = 5`, `STRONG_BUILDUP = 8`, `STRONG_MAX_CLIP = 25`,
`CLUSTER_WINDOW = 6`, `MERGE_GAP = 1`.

Short clips skip all of this. The detector only suggests a trim on a short
clip, and only from audio or goal-box evidence. Handheld pan and zoom make
whole-frame motion a poor cue, and a wrong trim would cut the moment the
clip was filmed for.

Signals are cached per recording (`cache/<source>-signals.npz`, keyed by
goal boxes). Re-tuning and re-analysing take well under a second. Changing
goal boxes decodes again and clears learned tuning. Calls stay.

### Player evidence (optional)

`vision/detectors.py` behind one interface, CPU, OpenCV DNN, COCO person
class for players (and the COCO sports-ball class from the same network for
the ball, below):

- **YOLOX-S** (OpenCV Zoo), 640×640
- **RF-DETR Nano**, 384×384

`vision/players.py` turns boxes into counts. For each re-checked candidate,
one frame per second from 6 s before to 2 s after the moment, plus 40 frames
spread over the file to learn what is usual.

- **Players near a goal**: feet (bottom centre of the box) inside the marked
  goal box widened by half its size on every side. Added when the peak is
  at least 2 and at least 2 above usual. Strengthens the moment and can
  stretch the end (giving up buildup to stay within the clip's limit).
- **Bunch**: most people within two body heights of any one person. Added
  when the peak is at least 4 and at least 3 above usual.
- **Lens blocked**: a person taller than 35% of the frame covering at least
  30% of a goal box. "Motion near the marked goal" is withdrawn; a moment
  with nothing else is dropped.

**Ball into the goal** (`vision/ball.py`), only with a detector on and a
goal marked, and only for candidates with motion in a goal mouth. In a wide
shot the ball is a few pixels across and the whole frame misses it, so the
detector looks for the ball in a crop around the goal named in the moment's
reason (the goal box widened by its own size on every side), 8 frames a
second from 2.5 s before to 1.5 s after the moment. Detections are linked
into tracks (nearest neighbour, at most 0.6 frame widths a second, gaps up
to 1.2 s). The ball in play is the moving track the detector was surest of.
It counts as **ball went into the <goal>** when it is seen clearly outside
the box, then inside, and in the next 1.5 s inside at least as often as
outside (vanishing into the net is fine), and the box was empty before the
approach (a ball still in the net from the last goal is not a new one). Not
when the lens is blocked. That adds 2.5 to the strength, tags the
suggestion **goal** (unless AI review calls it a save or a near miss), and
moves the clip's moment to when the ball went in, keeping 6 s before and the
reaction after.

ByteTrack was evaluated and not added. Counts at 1 fps do not need
identities. The app uses 1×1 tiles (no tiling): crowding near a goal and
near the lens is where people are large. Tiling raises distant recall and
false positives and costs several times the time (`docs/BENCHMARKS.md`).

Live overlay: the browser posts the frame it is showing (960 px long side,
JPEG) to `POST /api/sources/<id>/live`. One frame in flight. Boxes older
than 0.6 s fade. On an Apple M4, YOLOX was about 57–69 ms/frame and
RF-DETR Nano about 81 ms.

### AI review (optional, off by default)

After detection, a local vision model looks at the strongest few suggestions
the user has not touched (default 6). Endpoint must be loopback. Tested
model: Qwen3.5 9B via Ollama. About a minute per suggestion on an Apple M4,
half of it the celebration check.

- **Input:** 12 frames from 20 s before to 8 s after the moment (at most
  40 s), 768 px on the long side, timestamps burned in.
- **Output:** JSON schema: `label` (likely goal, save, near miss, other,
  uncertain), `start` and `end` inside the window, short `reason`. Bad JSON,
  unknown labels, times outside the window, or an empty reason are rejected.
- **Effect:** re-rank (likely goals, then saves and near misses, then
  unreviewed or uncertain, then other). Where the proposed window makes the
  clip longer, up to 15 s, it becomes a suggested trim the user applies.
  The AI never cuts into the detector's clip. Kept, skipped, or trimmed
  clips are never touched, including while review is running.
- **Celebration check:** 7 frames from 2 s before to 12 s after, at 1024 px,
  asking only whether players are celebrating. "Yes" makes it a likely goal.
  "No" and "unsure" change nothing. Adds about 30 s per suggestion. In
  testing a "yes" was never a false celebration; a "no" is not trusted.
- **Failure:** missing model, Ollama down, timeout, or invalid answer leaves
  suggestions as detection made them, and the source card says what happened.

### Learning from calls (`coach.py`)

One recording at a time. Nothing carries over. Defaults never change.

- **Explain.** Compares each signal with its bar over the window where its
  evidence would be. Says suggested, cut by the cap, filtered, or missed.
  Live view shows the same numbers every 0.5 s.
- **Re-tune.** Each bar is scaled from the default, never from the previous
  tuning, so the same calls always give the same bars. A missed highlight
  lowers a bar to just under that highlight's evidence, no lower than half
  the default. "Not a highlight" can raise a bar, with three limits: at
  least one confirmed highlight, never past a confirmed highlight, and at
  most one unreviewed suggestion dropped per rejection honoured.
- **Resemble.** Each candidate is compared with calls on four numbers
  (loudest rise, seconds of noise, goal-box movement, drop in play after).
  Within distance 1 of up to three calls, strength moves by 1.5 and a reason
  names the nearest call ("like your goal at 46:50"). This happens before
  the cap.

### What was measured (short)

Synthetic match (`scripts/make_demo.py`): 3/3 goals with buildup in every
configuration. That proves mechanics, not quality.

Real footage is not fully labelled, so real-world recall is unmeasured.
On the labelled windows that exist: the one confirmed Veo goal is found but
its clip starts after the attack began; with the goal marked, player
detectors trim the indoor recording's suggestions and lift its one save;
AI review puts the goal and the save at rank 1 but the first look mislabels
the goal (the celebration check then marks it a likely goal). Camera-pan
cue on two Veo matches moved labelled highlights up and, on a quiet night
match, found many more attacks that ended in a stoppage (a mix of shots and
ordinary build-up).

Ball into the goal, on the synthetic match with both goals marked
(`scripts/eval_highlights.py --ball on,off`): goals tagged **goal** went
from 0/3 to 2/3 with YOLOX and with RF-DETR Nano, with no false goal tags;
goals found stayed 3/3; each tagged goal's moment is within 0.5–1.0 s of the
labelled finish. Detector time went from 1.3 to 3.7 s per minute of footage
(YOLOX) and 1.7 to 4.9 (RF-DETR). Whole-frame ball detection found the
7 px synthetic ball in about 1 frame in 5; the goal crop is what makes it
work. Real footage is not measured yet.

Tried and dropped (2026-11): restart frames for the AI, soccer cues in the
main prompt, treating a celebration "no" as evidence, referee whistles,
portrait auto-crop that follows play. Details in `docs/DETECTION.md` §7.

Open improvements, in the doc's order of payoff: tell cheering from talking;
ignore people near the camera without a detector; tile only around marked
goals for distant players; net cues, and ball tracking without a marked goal; restart detection; camera-motion
compensation for handheld clips; fit thresholds from labelled matches
(`scripts/eval_detection.py`).

---

## Export

`export.py` re-encodes on the CPU. About 10× realtime for 1080p on an
M-series Mac. Every clip is rotated upright and normalised to 30 fps and
stereo AAC, then concatenated.

Layouts: `auto`, 16:9, 9:16, 1:1. `auto` picks from the clips.

Templates:

- **plain** — original footage only.
- **recap** — opening title, scoreboards, animated captions, fades between
  clips, end card. Artwork is local PNG from `recap.py` (Pillow), composited
  by FFmpeg. The player and the export share that artwork via `GET /api/artwork`.
- **instagram** — 1080 × 1920, regardless of the saved shape. The title
  overlays the first play for up to 1.8 s. Scoreboards, captions, fades
  and the optional three-second end card use the recap pipeline. The full
  shot fits over blurred fill unless a crop is set. **Pan** eases between
  start and end crop positions on the rendered clock. **Follow subject**
  tracks a first-frame point on wide shots up to 24 s using local optical
  flow. If the track is unreliable or cannot fit one pan, the shot stays
  wide. Preview plays match sound. Export can loop a local music file,
  line it up with nearby beats and duck it under loud match sound. The
  original shape returns when switching to Cut or Recap.

Styles sit beside the template. `none` leaves the picture alone and uses
the same encode path as before. `cinematic` and `hype` render each clip's
plan first (slow motion, freeze, zoom, kinetic text), then the usual fit,
portrait crop, recap overlays and concat. See `docs/DIRECTOR.md`. A plan
that fails to render falls back to the plain clip. Tagging a clip rewrites
the effects you have not edited, so the title appears without changing the
style. The freeze is silence, with a short fade at each speed change.

---

## Command line

```sh
watch-the-goal [VIDEOS_OR_FOLDERS...] [--workspace DIR] [--host 127.0.0.1] [--port 8765] [--no-browser]
watch-the-goal detect match.mp4 [--goal x,y,w,h ...] [--detector none|yolox|rfdetr-nano] [--review] [--review-model MODEL] [--review-max N] [--debug-dir DIR]
watch-the-goal models [list | download yolox rfdetr-nano]
watch-the-goal --version
```

`detect` prints JSON: video path, duration, stats, moments (with optional
`review`). Notes go to stderr. A missing reviewer leaves moments unchanged.

Models download only when asked, from pinned revisions with checksums
(`vision/models.py`).

---

## HTTP API

Bound to 127.0.0.1:8765 by default. JSON errors for user mistakes. Video
responses support HTTP Range so `<video>` can seek.

### Replay

`GET /replay` opens the local viewer. Under `/api/replay/`, GET `jobs` or
`result`, `video`, `parquet` with `?id=` for the latter three. PUT `video`
with binary body, `X-Replay: 1` and query parameters `name,model,start,seconds`
and optional `ocr=0|1`. Zero seconds means through the end. GET `ocr` checks
the number reader. POST `full` with id reuses an upload.
POST JSON to `sample` (start, seconds), `cancel` or `retry` (id), `edit`
(id, revision, edit), `ask` (id, question, ollama) or `clip` (id, start, end).
GET `profiles`, `history?profile=<uuid>` and `player?id=<job>&track=<id>`
provide profile choices, linked appearances and per-sample player evidence.
POST `coach` takes id, revision, track, frame, question and optional ollama.
Player edit actions include profile, unlink, join, separate and bookmark. Open
`/replay?player=<track>&frame=<sample>#<job>` to follow a saved play.
Replay routes check local host and origin. Editor routes follow.

### GET

| Path | Returns |
| --- | --- |
| `/`, `/index.html`, `/static/…` | UI |
| `/api/state` | full project snapshot plus `can_undo`, active `jobs`, `workspace`, `writers` (per provider: `ready`, `via`, `pasted`, `login_command`), `reel_signature` |
| `/api/jobs/<id>` | one job |
| `/media/<source_id>` | preview proxy or the original file |
| `/api/sources/<id>/frame?t=&w=` | JPEG still |
| `/api/sources/<id>/activity` | activity series for the timeline |
| `/api/sources/<id>/evidence` | evidence ticks |
| `/api/sources/<id>/explain?t=&label=` | coach readout at a time |
| `/api/sources/<id>/labels.json` | downloadable labels file |
| `/api/sources/<id>/waveform?start=&end=` | audio peaks |
| `/api/artwork?kind=&text=&layout=` | recap PNG |
| `/api/models` | detector download status |
| `/api/review/check` | whether Ollama answers |
| `/api/live` | name of the live detector |
| `/exports/<file>.mp4` | a finished reel |

### PUT

| Path | Body |
| --- | --- |
| `/api/upload?name=` | raw file bytes; copied into `media/`. Refuses if free disk would drop below 512 MB. |

### POST

| Path | Does |
| --- | --- |
| `/api/import` | `{paths: [...]}` files or folders, read in place |
| `/api/sources/<id>/goals` | set goal boxes, clear tuning, re-analyse |
| `/api/sources/<id>/play` | set or clear match window, re-analyse long sources |
| `/api/sources/<id>/analyze` | run detection |
| `/api/sources/<id>/review` | run AI review |
| `/api/sources/<id>/calls` | `{label, t?, clip_id?}` |
| `/api/sources/<id>/retune` | learn thresholds from calls |
| `/api/sources/<id>/tuning/reset` | back to defaults |
| `/api/sources/<id>/live?t=` | JPEG frame → live boxes and signal readout |
| `/api/models/<name>/download` | fetch YOLOX or RF-DETR |
| `/api/clips` | `{source_id, start, end}` manual clip |
| `/api/clips/<id>/plan` | rebuild that clip's edit plan, keeping effects the user edited |
| `/api/clips/<id>/proposal` | AI suggested trim for one request |
| `/api/undo` | pop one history snapshot |
| `/api/recap` | save template, title, end card, scoreboards, captions and optional local `music` path for Instagram |
| `/api/reel/feature` | `{clip_id}` pins a finish for the next build. Null clears the pin. |
| `/api/reel/instagram` | `{target?}` builds the cut, default 32 seconds, range 12–90 |
| `/api/clips/<id>/follow` | `{x,y}` in the full first frame, both 0–1. Returns `tracked` and saves a reliable pan. |
| `/api/chat` | `{provider, message}` Claude or ChatGPT edits the reel; applied and saved |
| `/api/reel/draft` | `{provider, key?, model?}` draft text; does not save |
| `/api/ai/key` | `{provider, key}` hold an API key in memory for this session; blank forgets it |
| `/api/ai/login` | `{provider}` start `claude auth login` or `codex login` in the background, or say what to run |
| `/api/ai/refresh` | check the logins again; returns `writers` |
| `/api/reel/auto` | `{target}` seconds 1–600, or omit for every suggestion |
| `/api/order` | `{ids}` reel order |
| `/api/settings` | layout, style (`none`, `cinematic`, `hype`), detector, ai_review (endpoint must be local) |
| `/api/export` | `{layout?}` start export job |
| `/api/reset` | empty the project; files on disk stay |

### PATCH

`/api/clips/<id>` — `start`, `end`, `status`, `apply_trim`, `crop`, `crop_end`, `expected`, `effects` (marks each changed effect `edited`).

### DELETE

- `/api/clips/<id>`
- `/api/sources/<id>`
- `/api/sources/<id>/calls/<call_id>`

The three `/api/ai/*` calls need a JSON body and refuse a request whose
`Origin` is another site, because one starts a process and one holds a key.

Each export record in `project.json` has a `signature`: a hash of what the
export read (kept clips in order with trims, framing and plans, style,
effective shape, title and captions when enabled, plus the pan, music path
and music modification time for Instagram). `/api/state` gives the current
one as `reel_signature`; when they match, the export button offers the
download.

Jobs (`jobs.py`) are the long operations: analysis, preview proxy, export,
review, retune, model download. The UI polls `/api/jobs/<id>` and `/api/state`.

---

## UI

`watch_the_goal/static/` — `index.html`, `app.js`, `style.css`. No bundler.

Three columns:

- **Footage** — sources, drop target, per-recording analysis, trim match,
  mark goals, tags.
- **Preview + timeline** — `<video>`, composition canvas (recap framing),
  live overlay, transport,
  zoomable timeline with candidate / kept / skipped clips, evidence ticks,
  and the user's calls. The transport has volume and mute, and **+ Clip**
  with its call menu. The measurement note opens on **Why?** or after a
  call, not on every selection.
  Scrub tip shows a frame.
- **Reel** — a length bar, Fill, and one row per clip: a frame, its tag
  and its time. Drag to reorder. Move and remove appear when the pointer
  is on a row. Cut, Recap, Instagram and Analytics stay at the top. Three rows stay pinned at the
  bottom: Style and Shape dropdowns; the chat box with a Claude/ChatGPT
  switch at its start; Play and one Export button (progress, then Download).
  Suggestions and the walkthrough (saved as `feedback.md`)
  sit under the list. Slow, Hold, Zoom and Title are on the open clip,
  not on every row. Trimming a clip moves the freeze onto the finish
  inside the new in and out, and that point is saved on the clip so the
  exported video holds the same frame. The preview applies the plan on the composition
  canvas: zoom crop, playback rate, a hold on the freeze, and the same
  kinetic title plate the export uses.

State comes from `/api/state`. The page does not keep a second source of
truth.

---

## Development

```sh
uv sync
uv run pytest -q
uv run watch-the-goal --workspace /tmp/wtg-dev
```

Tests build their own small videos with FFmpeg. Replay unit tests run offline.
`tests/test_skills.py` keeps `.agents/skills/` and `.claude/skills/` identical.
Agent skills in the repo: soccer-vision, webapp-testing, video-qa,
ffmpeg-essentials.

UI browser test (needs the `e2e` group and Playwright):

```sh
uv run python scripts/make_demo.py --quick
uv run --group e2e python scripts/e2e_ui.py demo/footage/sunday_match_wide.mp4 demo/footage/phone* --goal 70 --instagram --out bench/e2e/instagram
```

The workspace rule for this repo (`AGENTS.md`) says: use `uv run pytest -q`
for the suite, and for web UI changes follow
`.agents/skills/webapp-testing/SKILL.md` and use a temporary workspace for
browser testing. The same file requires `PROJECT.md` to be updated in the
same change whenever a feature, improvement, bug fix, API, detection change,
or pull request makes this briefing wrong.

### Scripts

`uv run --group e2e --extra replay python scripts/e2e_replay.py --parquet`
checks real Metrica playback in a temporary workspace. Add `--video clip.mp4`
or `--ollama` with local models. `scripts/bench_replay.py` measures throughput,
memory and optional labelled point matching.
`uv run --group e2e --extra replay python scripts/e2e_players.py` tests
selection, profiles across two windows, follow mode, coaching, outcomes,
reports and mobile links. Add `--video clip.mp4 --ollama` to test local
video selection and fragment reconnection on a clip with separated tracks
and route a question through the local model.
`uv run --group e2e python scripts/e2e_full_match.py <job-directory>` exercises
a finished long replay with numbered returns in an isolated workspace.

| Script | Role |
| --- | --- |
| `scripts/make_demo.py` | synthetic match and phone clips, fixed seed |
| `scripts/demo_reel.py` | export a reel from the four demo files |
| `scripts/eval_detection.py` | score detection against labelled goal times |
| `scripts/eval_highlights.py` | goals, buildup, false suggestions, goal tags, anchor error, time, per detector, ball tracking on/off (`--ball on,off`), with and without AI review |
| `scripts/label_people.py`, `scripts/bench_detectors.py` | person-detector recall, false positives, speed |
| `scripts/eval_tracking.py` | ByteTrack vs no tracking, throwaway environment |
| `scripts/e2e_ui.py` | Playwright through the real UI |
| `scripts/check_reel.py` | exported MP4 vs the project |

Demo files (`demo/README.md`), all generated, all git-ignored:

| File | Stands in for |
| --- | --- |
| `sunday_match_wide.mp4` | 6 min tripod match, 1280×720, 25 fps, audio. Goals at 70 s, 176 s, 296 s |
| `phone_goal_portrait.mov` | portrait, stored sideways with rotation metadata, HEVC |
| `phone_goal_60fps.mp4` | 1920×1080, 60 fps |
| `phone_chance_noaudio.mp4` | no audio track |

Decoys: a loud argument at 128 s, a shot wide at 236 s.
`--quick` renders half-size frames (what CI uses).

Changing detection: unit test in `tests/test_detect.py` with hand-built
`Signals`, then eval on the synthetic match and any labelled real footage,
reported separately. See `CONTRIBUTING.md`.

### CI (`.github/workflows/ci.yml`)

- **test**: Ubuntu and macOS, Python 3.10 and 3.13, `uv run pytest -q`
- **demo**: render synthetic footage, `eval_detection.py` with and without
  goal areas, `demo_reel.py`
- **e2e**: Playwright on the real UI — baseline with no models, AI review
  enabled but unreachable (fallback), recap in landscape and portrait,
  Instagram with analytics filters, moving crop and playback

Pull requests: open against `main`. Once GitHub assigns a number, title is
`(#<PR number>) : <short description>`. Merge or squash commit subject uses
the same form so the commit on main links back. See `AGENTS.md`.

---

## Known limitations

- Replay IDs, shirt groups, camera motion, role and
  event estimates can be wrong. A ground-plane mapping cannot resolve
  airborne balls. Partial views bias team measurements. Real video tactical
  accuracy has not been established. Re-identification is match-local.
  Occlusions, motion blur, overlapping games, reused numbers and similar kits
  cause false links and fragmentation. Check OCR and joins before analysis.
  The ball is missing from most samples (found in 30% of one full match),
  can belong to a neighbouring pitch, and a ball that lies still for 5 s
  or more can be taken for an object beside the pitch.
  Full results load in memory. Reduced sampling can miss fast actions.
  Interceptions, recoveries and support runs are proximity heuristics.
- Highlight suggestions come from sound and motion. The optional detector finds people,
  and the ball only near a marked goal (ball into the goal is measured on
  synthetic footage only, 2 of 3 goals). Quiet goals are easy to miss. Indoor domes and people walking
  past the lens cause false alarms.
- AI review is slow (about a minute per suggestion) and often wrong on distant
  footage. Treat it as a second opinion. When it sees a celebration it marks
  a likely goal. It can miss a celebration. In testing it never saw one that
  was not there.
- Multiple files are separate recordings. There is no automatic syncing.
- Dropped files are copied into the workspace. For big match files, paste the
  path so the file is read in place.
- Export re-encodes on the CPU.
- Real-world recall is unmeasured. Labelled matches are welcome.
- Person detectors at 1×1 miss most distant players (YOLOX distant recall
  about 0.07, RF-DETR Nano about 0.16 on the labelled frames in
  `docs/BENCHMARKS.md`).

---

## Release history

**0.1.0** (2026-11-25) — first release. Import, suggestions, review/keep/skip,
tags and re-tune, auto-fill, match trim, timeline, match recap, MP4 export,
optional YOLOX / RF-DETR and Ollama review.

**Unreleased** (after 0.1.0):

- Match replay finds the ball far more often: close-up crops plus a check
  that drops bags, markers and other things that never move. Detection takes
  three to four times as long. Earlier replays keep their old tracks until the
  recording is imported again.
- The few strongest suggestions keep 18 s of buildup and run up to 25 s, so a
  goal keeps the attack that led to it. The rest stay 5 to 15 s.
- A replay whose video file is missing says so and still plays its tracks.
  Importing that recording again no longer reopens the broken replay.
- Clips that sit close together on a zoomed-out timeline no longer cover
  each other, so each one can be clicked.
- Follow mode shows observed spans on the timeline and distinguishes
  predicted jersey numbers from track IDs. Tighter motion gates and partial
  digit handling reduce switches near the sideline.
- Replay supports full recordings, resumable detection and OCR batches,
  automatic re-identification, jersey evidence and reversible links.
- Players adds a searchable roster, video and pitch selection, reusable
  profiles, fragment review, Follow player, playhead statistics and coach,
  highlight sequences, personal history and printable reports.
- Match replay adds Metrica Sports tracking, local resumable video jobs,
  synchronized pitch and video, reviewable tracks and events, tactical
  overlays, timestamp-linked analyst tools and report, tracking and clip exports.
- Replay and Performance share one header. Navigation stays visible on
  narrow windows, Review explains how to pick a track before correcting it,
  the import dialog lays out the jersey-number option on one line, and
  in-app actions no longer use the external-link arrow.

- Reimporting a phone video while its preview is pending reuses the running
  job so two encoders cannot overwrite each other's work.
- Instagram builds an undoable portrait story around a featured finish,
  with an opening overlay, optional subject tracking, adjustable pan and
  a local music mix. Existing templates keep their saved shape.
- Reel analytics adds a timed filmstrip, duration breakdown and filters by
  recording, decision and tag. Jump from a result to its clip.

- Celebration check in AI review (a "yes" makes a likely goal).
- Reel panel: edit, remove, add a clip at the playhead.
- Suggestions list under the reel, strongest first, with add-one and add-all.
- Suggested clips shortened to 5–15 s. Untrimmed suggestions in old projects
  are shortened on open. Clips the user trimmed stay as they are.
- Walk through plays each suggestion and asks what it actually is. Goals,
  saves, chances, tackles and "not a highlight" become calls. Shot, buildup,
  foul and assist are saved in the workspace `feedback.md` for a later pass.
- Claude and OpenAI captions use the Claude Code and ChatGPT logins already
  on the machine. A pasted key or an environment variable still selects the
  API. Gemini stays key-only. Only the reel text is sent.
- A chat on the reel asks Claude or ChatGPT to trim, move the hold,
  keep or drop clips, set the style, write a caption, set the scoreboard,
  opening title and end card, and aim the zoom at
  the left goal, the right goal, or the other end. Chat can switch templates.
  A caption or score turns Recap on for a plain cut and keeps Instagram
  active. The same logins are used.
  Only the clip list is sent. Edits are applied and saved, so the export holds that frame.
- Each suggestion is tagged from its evidence: shot, chance, buildup, and
  goal only when AI review sees a celebration. A foul or an assist is not
  guessed.
- The measurement note is for the clip on screen. It opens on **Why?** or
  after a call, not every time a clip is selected.
- Cinematic and Hype edit plans: slow motion, freeze, short zoom and a tag
  title, each with a reason. They start unchecked. Style None keeps the previous export path.
  Tagging updates the title immediately. The reel shows source length and
  rendered length. See `docs/DIRECTOR.md`.
- Volume slider and mute (`M`) in the transport, remembered in the browser.
- **+ Clip** (and the reel's **+**) asks what the clip is: Goal, Save, Near
  miss, Chance, Tackle or No tag. A tagged clip is a call. The separate Goal
  button is gone (`G` still marks a goal).
- Ball into the goal: with a detector and a marked goal, the ball is followed
  in a crop around that goal; a ball that goes in and stays tags the
  suggestion **goal** and anchors the clip there. 2 of 3 synthetic goals,
  no false goal tags, detector time about 2.5× with a goal marked.
- Top bar is **Add videos** (files or a path) and **Settings**. Settings
  holds AI sign-ins (start the Claude or ChatGPT login, paste or forget a
  key), the detector, AI review and New project. The recap dialog no longer
  has a key field.
- The bottom of the reel is three rows instead of five: Style and Shape are
  two dropdowns, the Claude/ChatGPT toggle row is a small switch inside the
  chat box, then Play and Export.
- Export and Download are one button that shows progress, downloads when
  done, and turns back into Export when the reel changes.

---

## Design constraints to keep if you change it

1. Every suggestion says why, in words a player understands.
2. Nothing claims a confidence the system cannot back up. `strength` is
   internal ranking only.
3. Footage stays local. The only network on the default path is the browser
   talking to 127.0.0.1. Caption AI and the editor chat send text the user
   asked to send, using their Claude or ChatGPT login, or their own key.
   The chat sends the clip list, never footage or file names. Detector weights download
   only when asked. AI review only talks to loopback.
4. User trims, keeps, and skips beat the detector and the reviewer.
5. Optional detectors and reviewers fail open: the baseline result remains,
   and the UI says what failed.
6. One Python package, stdlib HTTP server, vanilla JS, no build step.
