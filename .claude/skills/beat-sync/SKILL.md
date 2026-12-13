---
name: beat-sync
description: Time image sequences, takes and text to a music track in DaVinci Resolve - measure the music's tick grid (tempo, 8th/16th ticks, impacts, drops) from the audio, mark every tick on the timeline, and move cuts so each image lands on a tick and each section on an impact or drop. Use when the user asks to sync images to the beat / music ticks / "tique", time a flicker or image sequence to a drop, mark the beats, or says the cuts feel off the music.
---

# Beat sync: tick grid → markers → cuts on the ticks

The chain: **music item on the timeline → `beat_grid.py analyze` (ticks in timeline frames) → markers → cut plan
→ SetStart/SetEnd in Resolve → verify every cut against the grid**. Run from the repo root in Git Bash after
`source scripts/env.sh`. The beats JSON and marker lists are build output in `out/<stem>/`, never committed.

WhisperX is the wrong tool here: it transcribes speech and has no idea where a beat is. The grid comes from
onset detection on the audio itself (`scripts/beat_grid.py`, numpy only, runs under `$WHISPERX_PY`).

## 1. Where the music sits
Work on a duplicate of the user's timeline (the user names it; theirs stays as the fallback). Read the music item
(the track named `Music`, or the audio item the user points at) with `GetItemListInTrack`:
- `record` = `item.GetStart() - timeline.GetStartFrame()` (timeline frame where it starts)
- `source_offset` = `item.GetLeftOffset()` (frames trimmed off the track's head)
- the file = `item.GetMediaPoolItem().GetClipProperty("File Path")`

## 2. Analyze
```bash
"$WHISPERX_PY" scripts/beat_grid.py analyze "<music file>" --fps <timeline fps> \
    --source-offset <frames> --record <frame> --out out/<stem>/<stem>.beats.json
```
It prints the tempo, the tick length in frames, the median onset-to-grid error, a bar map and the impacts/drops.
- **Subdivision is detected** (16ths, else 8ths, else quarters): the finest grid whose off-beat slots still
  carry transients. Force it with `--subdiv 2|4` when the user hears a different pulse.
- **Tempo**: a whole-number BPM is preferred when it fits within 1 %; otherwise the measured tempo stands
  (rendered music can drift a few ms a minute). Every tick keeps `frame_exact`; `frame` is that rounded, so a
  cut can be up to half a frame off a tick. That's below what anyone hears.
- **Bar map**: one character per tick (`#` strong, `+` tick, `.` weak, blank silent). A run of `#` is a
  flicker section (one image per tick). Sparse `+` is a breath: hold images longer or show a video take there.
- **Impacts**: a jump of 7 dB or more against the level before any swell, snapped to a tick. Put section
  changes there (a hero video, the big word).
- **Drops**: bars whose tick density or loudness jumps. Start an image run there.
- Sanity check: listen to, or look at, the per-frame loudness around one impact. If the grid error is above
  about 30 ms, or the user disagrees by ear, re-run with another `--subdiv` before cutting anything.

## 3. Markers
```bash
"$WHISPERX_PY" scripts/beat_grid.py markers out/<stem>/<stem>.beats.json > out/<stem>/markers.txt
```
Colours: **Red** DROP, **Pink** IMPACT, **Yellow** strong tick, **Cream** tick (`--min-level 3` = strong only).
Resolve only takes its own marker colours (Blue, Cyan, Green, Yellow, Red, Pink, Purple, Fuchsia, Rose,
Lavender, Sky, Mint, Lemon, Sand, Cocoa, Cream); anything else fails silently.
Add them with `run_script_unsafe` (it has to read the file): `timeline.AddMarker(frame, color, name, note, 1)`,
where frame is relative to the timeline start. Delete existing timeline or clip markers only when the user says
so (`DeleteMarkersByColor("All")`). Otherwise delete only the old beat markers (names DROP / IMPACT / strong /
tick).

## 4. Plan the cuts
- Image runs: one image per tick (or `--every 2` for half speed) from the run's start tick:
  `"$WHISPERX_PY" scripts/beat_grid.py plan out/<stem>/<stem>.beats.json --start <frame> --count <images>`
- Section boundaries (video takes, the cut after a run) go on an impact or a drop when one is within a beat.
  Otherwise use the nearest strong tick. Keep the user's image order and count. If a run doesn't fit between two
  hits, move the run's start one or two ticks earlier: don't drop images and don't make 3-frame images.
- Ramps the user built by hand (1-1-1-2-4 frame flickers, slow holds) keep their shape; snap only where the ramp
  lands back on the steady pulse.
- Text and graphics enter on a tick too (`start` = a tick frame).

## 5. Retime in Resolve (keeps transitions, keeps clip properties)
`TimelineItem.SetStart(frame)` / `SetEnd(frame)` trim or extend in place. Never rebuild the track: that loses the
user's dissolves and flashes.
- **Two passes**: first shrink every item toward its new range, then grow. A grow never overwrites a neighbour
  that way.
- **Never shrink a clip to zero frames**: Resolve deletes it. Shifting a run of 1-frame clips needs the
  neighbour moved first, or the clip re-appended (`AppendToTimeline` with `recordFrame`, `mediaType` 1).
  Copy its transform from a sibling.
- A clip with `GetLeftOffset() == 0` has no head handle: its start can only move later (that trims its first
  frames). Same for the tail with `GetRightOffset()`. Plan around those clips first.
- Re-fetch items after every edit (`GetItemListInTrack`): edited item handles can go stale and return None.

## 6. Verify
List the edited track(s): every cut that isn't a tick frame (except ramps the user built on purpose), every gap,
and every transition still present. Look at a thumbnail sheet across the timeline. Save the project, and tell the
user which takes lost head frames to stay on the grid.
