---
name: graphics-captions
description: Put animated captions and graphics (name tags, stat cards) on a cut in DaVinci Resolve. Builds a HyperFrames project from the transcript mapped through the edited timeline, renders it as a transparent ProRes 4444 overlay and lays it on a "Graphics" track over the cut. Use when the user asks for captions, subtitles, legendas, text on screen, callouts, lower thirds, graphics or motion graphics on a video, usually after the cut and the grade, before the sound (edit-video step 3).
---

# Graphics + captions: one transparent HyperFrames overlay on V2

The chain: **Resolve timeline (read back) → words in timeline time → HyperFrames project → transparent .mov →
V2 "Graphics" track**. The overlay is one clip covering the whole timeline, so it never touches the cut, the audio
or the grade. Run from the repo root in Git Bash after `source scripts/env.sh`. Nothing produced here is committed.

HyperFrames (HeyGen, Apache 2.0) renders HTML + GSAP to video, frame by frame, deterministically. Its skills are
installed globally (`~/.claude/skills/hyperframes*`, `media-use`, ...; reinstall with
`npx skills add heygen-com/hyperframes --all -g -a claude-code -y`). Read `/hyperframes` (contract) and its
`references/captions.md` before changing the templates. Run its CLI only through the launcher, in the project
folder: `node "$HYPERFRAMES_CLI" <command>` (never bare `npx hyperframes`). Skip its "usage note"
(`events`/`feedback` telemetry) unless the user asks for it.

## 1. Read the cut back from Resolve (`run_script_unsafe`, it writes a file)
Always read the live timeline: the user trims by hand, so the cut list is stale.
```python
import json
tl = project.GetCurrentTimeline(); t0 = tl.GetStartFrame()
items = [{"name": i.GetName(), "start": i.GetStart()-t0, "end": i.GetEnd()-t0, "src_in": i.GetLeftOffset()}
         for i in tl.GetItemListInTrack("video", 1)]
d = {"timeline": tl.GetName(), "fps": float(tl.GetSetting("timelineFrameRate")),
     "width": int(tl.GetSetting("timelineResolutionWidth")), "height": int(tl.GetSetting("timelineResolutionHeight")),
     "frames": tl.GetEndFrame()-t0, "items": items}
open(r"C:\Users\quiel\Projects\v-ops\out\STEM\STEM.timeline.json", "w").write(json.dumps(d, indent=1))
```
(`src_in` is the source frame of each piece; it works for `.enhanced.mov` too, same timing as the raw clip.)

## 2. Propose callouts
Read the transcript and write `out/STEM/STEM.callouts.json`. Rules of thumb (vertical reels):
- **Name tags** (`tag`) the first time a named subject appears (a species, a person, a place, a product).
- **Stat cards** (`stat`) for a number the speaker says (counts up to it). Use only numbers actually said:
  never invent facts.
- About one callout every 6-10 s; never two at once. 2.4-2.8 s each. `at` = the word it lands on.
```json
[{"kind": "tag",  "at": "Araponga", "label": "Ave", "text": "Araponga", "dur": 2.6},
 {"kind": "stat", "at": "100", "label": "O canto passa de", "value": 100, "unit": "dB", "dur": 2.8}]
```
Optional per callout: `nth` (the n-th time the word occurs), `offset` (s). Show the list to the user with the
captions unless they said to go straight to the timeline.

## 3. Build, check, look
```bash
"$WHISPERX_PY" scripts/graphics.py styles                        # list styles (* = default)
"$WHISPERX_PY" scripts/graphics.py build STEM [--style reels]    # -> out/STEM/graphics/
cd out/STEM/graphics
node "$HYPERFRAMES_CLI" lint
node "$HYPERFRAMES_CLI" check --json > ../STEM.check.json # gate: "ok": true (pipeline.py gate reads it)
node "$HYPERFRAMES_CLI" snapshot --at 2.5,11.8,25.5        # one frame per callout + some captions
```
Read the `contact-sheet.jpg` it prints. Expected, harmless warnings for an overlay: `first_frame_empty`,
`film_silent`/`audio_none` (the sound is in Resolve), `outside_safe_zone` on the callouts' top edge only if
`callout_top` < ~300. Anything else: fix the style (`graphics-styles/`), never the generated HTML.

What `build` does: maps every WhisperX word through the V1 pieces (words in cut-out parts are dropped, a word
across an edit is clamped to its piece), groups 2-3 words (breaks at punctuation, at every edit point and at
gaps >= 0.15 s), and writes one `captions` composition (active word on an amber pill, group pop-in) plus one
sub-composition per callout. The canvas is 1080x1920 even for 720x1280 timelines: Resolve scales it to fit and
the text stays sharp for a 1080p export.

## Styles
Looks live in `graphics-styles/` at the repo root (see its README): one folder per style with a `style.json`
(canvas, grouping, tokens) and, only if it needs them, its own templates; everything else comes from `_base/`
through `extends`. Pick the style by the video's purpose; new looks are new style folders, never one-off edits.

## 4. Render and lay it on the timeline
```bash
node "$HYPERFRAMES_CLI" render --format mov --quality delivery -o "$("$WHISPERX_PY" ../../../scripts/paths.py free ../STEM.graphics.mov)"
ffprobe -v error -show_entries stream=codec_name,profile,pix_fmt,nb_frames -of compact ../../STEM.graphics.mov
```
Expect `prores|4444|yuva444p12le` and `nb_frames` = the timeline's frames (~1 s of render per second of video).
Then in Resolve (`run_script`; first delete an old overlay from track 2 if re-doing it):
```python
tl = project.GetCurrentTimeline(); mp = project.GetMediaPool()
clip = mp.ImportMedia([r"C:\Users\quiel\Projects\v-ops\out\STEM\STEM.graphics.mov"])[0]  # or the -v2 file render wrote
if tl.GetTrackCount("video") < 2: tl.AddTrack("video")
tl.SetTrackName("video", 2, "Graphics")
mp.AppendToTimeline([{"mediaPoolItem": clip, "startFrame": 0, "endFrame": FRAMES, "trackIndex": 2,
                      "recordFrame": tl.GetStartFrame(), "mediaType": 1}])
```
`recordFrame` is right here (an overlay at a fixed place), unlike the cut build. Verify with `get_image`
(source `timeline`) at a callout and a caption: clean edges, no black fringe, text in sync with the speech.
If the clip changes later, re-run 1-4 (the overlay is always rebuilt from the live timeline).
`build` also writes `out/STEM/graphics/events.json` (caption groups + callouts in timeline seconds), which the
`sound-design` skill cues its effects to: after re-running graphics, re-run sound-design too.

## Facts learned the hard way
- HyperFrames 0.10.41, Node 26, ffmpeg 9.1 work natively on Windows; the first `check`/`render` downloads
  chrome-headless-shell (~150 MB). Docker is not needed.
- `--format mov` = ProRes 4444 with alpha, which Resolve reads as Straight alpha and composites cleanly.
- Black `-webkit-text-stroke` on dark text inside the highlight pill turns mushy: the stroke is a CSS variable
  (`--sk`) on the text span and turns accent-coloured while the word is active.
- A `z-index: -1` pill behind a word needs `isolation: isolate` on the word (lint `negative_z_index`).
- The graphics track is named `Graphics`; the color-grade skill skips it, so the look never grades the text.

## Status: first pass, review on the first real video
Style (Montserrat 900 uppercase, amber `#ffb627` accent to match the autumn look, 3 words per group, captions at
y~1220/1920 over the chest, callouts at the top) was set on a test take on 2026-12-13 without the user's review.
Tune `graphics-styles/reels/style.json` with them (or make a new style), and write what they settle on into CLAUDE.md as general rules.
