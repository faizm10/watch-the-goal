# Changelog

All notable changes to Watch the Goal are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- Importing the same phone video twice during preview generation now shares
  one preview job.

### Added
- Instagram portrait reels with a featured finish, undoable story building,
  an opening title over play, adjustable pan, subject tracking and optional local music.
- A reel analytics dashboard with a clickable filmstrip, clip durations and
  filters for recordings, tags and decisions.
- Ball into the goal. With a player detector on and a goal marked, the app
  follows the ball in a crop around that goal. A ball that goes in and stays
  tags the suggestion **goal** and moves its moment to when it went in. On the
  synthetic match: 2 of 3 goals tagged, no false goal tags, detector time
  about 2.5× with a goal marked. Not measured on real footage yet.
- Volume slider and mute (`M`) in the transport, remembered in the browser.
- **+ Clip** and the reel's **+** ask what the clip is (Goal, Save, Near miss,
  Chance, Tackle, or No tag); a tagged clip is saved as your call.
- **Settings → AI sign-ins**: start the Claude or ChatGPT login from the app,
  or paste or forget an API key for the session.

### Changed
- The top bar is **Add videos** (choose files or paste a path) and
  **Settings** (AI sign-ins, detector, AI review, New project).
- The bottom of the reel is simpler: Style and Shape are two dropdowns, and
  the Claude/ChatGPT toggle row is a small switch at the start of the chat box.
- Export and Download are one button: it shows the progress, downloads the
  reel when done, and turns back into Export when the reel changes.
- Selecting a clip no longer opens the measurement note; **Why?** does.
- The separate Goal button is folded into **+ Clip** (`G` still works), and
  the recap dialog's key field moved to Settings.

### Added
- Cinematic and Hype styles. Each clip gets an edit plan from its finish,
  goal box and tag: slow motion, a freeze frame, a short zoom and a title
  such as `GOAL · 47'`. Effects say why, and an effect you change is kept.
  Style None exports exactly as before. See [docs/DIRECTOR.md](docs/DIRECTOR.md).
- AI review asks a second, narrower question about each moment: are players
  celebrating a goal? A "yes" makes it a likely goal, with what the model saw
  as the reason. In testing on a real match it never called a non-goal a
  celebration; it adds about 30 s per suggestion.
- Edit, remove and add clips from the Reel panel: **✎** opens a clip in the
  editor, **✕** takes it out of the reel, and **+ Clip at playhead** adds one.
- A **Suggestions** list under the reel shows every suggested moment not yet
  in it, strongest first, with **+** to add one and **Add all** to add them
  all. Auto-fill stops at the length you pick, so the rest are no longer
  hidden.

### Added
- Walk through plays each suggestion and asks what it is. The answers are
  saved in the workspace as `feedback.md`. Goals, saves, chances, tackles
  and "not a highlight" also become calls. Shot, buildup, foul and assist
  stay in that file for a later tuning pass.
- Claude and OpenAI captions can use the Claude Code and ChatGPT logins
  already on this machine. A pasted key still selects the API. Only the
  reel text is sent.
- Claude or ChatGPT can edit the reel from a chat on the reel: trim,
  move the hold, keep or drop a clip, change the style. Only the clip list
  is sent. The edits are saved, so the export holds the same frame.

### Changed
- Slow, Hold, Zoom and Title start unchecked. Check the ones that clip should use.
- The measurement note follows the clip you open, so crowd noise, rank and the title match that clip.
- The reel chat can set a caption in your words and aim the zoom at the left goal, the right goal, or the other end.
- The reel chat can also set the scoreboard, opening title, end card and slow-motion window, and turns Recap on so those words are in the export.
- Trimming a clip moves the freeze onto the finish inside the new in and
  out. That point is saved on the clip, so the exported video holds the
  same frame.
- A finished reel is one Download button.
- The reel keeps Cut and Recap on screen, with style, shape and export
  pinned underneath. A clip row is a frame, a tag and a time. Slow, Hold,
  Zoom and Title are on the open clip. Move and remove show when the
  pointer is on a row.
- A suggestion is tagged from the evidence that found it: shot, chance,
  buildup, and goal only when AI review sees a celebration. The reasons stay
  underneath the tag.
- Tagging a clip, or removing a tag, updates the Cinematic or Hype plan
  immediately. Effects you already changed stay. Audio under a style fades
  briefly at each speed change.
- Suggested clips are 5 to 15 s long: about 10 s of buildup and 4 s of
  reaction, instead of 17 to 30 s. Untrimmed suggestions in existing projects
  are shortened when the project opens; clips you trimmed yourself are kept.

## [0.1.0] - 2026-11-25

The first release.

### Highlights
- Import whole matches and phone clips by path, upload or drag and drop. Originals
  are read in place and never modified.
- Suggested moments with plain-language reasons, from crowd noise, motion in
  marked goal areas, play stopping after a burst of action, and, on
  auto-panning cameras like Veo, the camera following play to one end
  ([#6](https://github.com/faizm10/watch-the-goal/pull/6)).
- Review, keep, skip and re-trim clips, with keyboard shortcuts throughout.
- Tag goals, saves, near misses, chances and tackles as you watch, and re-tune
  detection from your calls ([#2](https://github.com/faizm10/watch-the-goal/pull/2)).
- Auto-fill the reel to about 45, 60 or 90 seconds, with one-step undo.
- Trim a recording to kick-off, halftime and full time
  ([#3](https://github.com/faizm10/watch-the-goal/pull/3),
  [#4](https://github.com/faizm10/watch-the-goal/pull/4)).
- Timeline controls: zoom, drag to scrub with a frame preview, playback speed,
  ±10 s skip and frame stepping ([#5](https://github.com/faizm10/watch-the-goal/pull/5)).
- Match recaps with an opening title, scoreboards, animated captions, fades
  between clips and an end card. The words can be drafted offline from tags and
  detection, or optionally by Claude, OpenAI or Gemini with your own key; only
  text is sent ([#7](https://github.com/faizm10/watch-the-goal/pull/7)).
- Export one MP4 in 16:9, 9:16 or 1:1, with every clip rotated upright and
  normalised to 30 fps and stereo AAC.
- Optional local extras: a player detector (YOLOX or RF-DETR Nano) and AI review
  by a vision model run with Ollama.

[Unreleased]: https://github.com/faizm10/watch-the-goal/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/faizm10/watch-the-goal/releases/tag/v0.1.0
