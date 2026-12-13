---
name: audio-polish
description: Polish the voice of a cut in DaVinci Resolve the way the user does by hand - measure the kept speech, raise it with clip gain to a loudness target, and hit a hard limiter (default -17 LUFS into -6 dBFS) so the voice sounds clear, crisp and saturated. Has named presets (reels, explainer, long-form). Use when the user asks for audio polish, to level / amplify / limit / normalize the voice, or to "do the audio" on a timeline, usually after the graphics and the voice cleanup (edit-video step 5).
---

# Audio polish: measured gain + hard limiter, baked in Resolve

Run **after `audio-enhance`** when the audio needs cleaning. After any enhance run, start again from step 1 here.

The chain is: **source → clip volume (measured gain, per-piece lift) → hard limiter on the A1 track → mix**.
The gain is **measured every time, never a fixed number**: the script solves the gain that lands the
kept speech on the target *after* the limiter has shaved off its share. Run from the repo root in Git Bash
after `source scripts/env.sh`. `STEM` is the clip stem. Nothing produced here is committed.

## Presets (`scripts/audio_presets.json`)
| preset | target (kept speech, after limiter) | limiter ceiling | extra |
|---|---|---|---|
| `reels` (default) | -17 LUFS | -6 dBFS | vertical talking head, short-form social: dense, saturated |
| `explainer` | -17 LUFS | -6 dBFS | lifts a second voice (phone / speaker) when it sits > 3 dB under the main voice, up to 12 dB |
| `long-form` | -16 LUFS | -3 dBFS | more headroom for minutes-long listening; uncalibrated starting point |

Pick by the video's purpose. If unsure, `reels`. `--target` / `--ceiling` override one run. When the user
settles on new numbers for a kind of video, edit the preset (or add one) instead of overriding every time.

## 1. Dump the timeline's pieces (reads what is on the timeline, so hand trims count)
`run_script_unsafe` (it writes a file):
```python
import json
STEM = 'CLIP'
tl = project.GetCurrentTimeline()
its = tl.GetItemListInTrack('audio', 1)
paths = {i.GetMediaPoolItem().GetClipProperty('File Path') for i in its}
assert len(paths) == 1, f'A1 mixes several sources: {paths}'
json.dump({'timeline': tl.GetName(), 'fps': float(tl.GetSetting('timelineFrameRate')), 'source': paths.pop(),
           'spans': [[i.GetSourceStartFrame(), i.GetSourceEndFrame()] for i in its]},
          open(rf'C:\Users\quiel\Projects\v-ops\out\{STEM}\{STEM}.spans.json', 'w'), indent=1)
result = {'timeline': tl.GetName(), 'items': len(its), 'track': tl.GetTrackSubType('audio', 1)}
```

## 2. Measure and solve
```bash
"$WHISPERX_PY" scripts/audio_polish.py out/STEM/STEM.spans.json --preset reels   # -> out/STEM/STEM.polish.json + VOLUMES
```
- Loudness is BS.1770 integrated + true peak (ffmpeg `ebur128`) over the kept pieces only.
- **Mono lands exactly like stereo**: a mono source is measured as dual-mono, which is how Resolve plays
  mono on a stereo track.
- The limiter is simulated with `alimiter` (lookahead, no auto-level) so the gain includes what it eats.
- With `explainer`, the main voice is the duration-weighted median piece loudness; quieter pieces get a lift.
- It stops if the gain needs more than Resolve's +30 dB clip volume.

## 3. Bake the gain in Resolve (`run_script`, paste VOLUMES)
```python
VOLUMES = [...]
tl = project.GetCurrentTimeline()
its = tl.GetItemListInTrack('audio', 1)
assert len(its) == len(VOLUMES), 'timeline changed since the dump: redo step 1'
ok = [i.SetProperty('AudioVolume', v) for i, v in zip(its, VOLUMES)]
result = {'set': all(ok), 'read': [round(i.GetProperty('AudioVolume'), 2) for i in its],
          'saved': resolve.GetProjectManager().SaveProject()}
```
Every piece stays its own clip with its own volume, so the user can still nudge any one of them.

## 4. The limiter on A1
The scripting API can add a Fairlight FX but **cannot set any FX or mixer parameter** (no ceiling, no threshold).
So the limiter lives on the A1 track's Dynamics and comes from a saved **Fairlight Configuration preset**.
This is MCP-only, no screen control (tested 2026-12-13: a fresh timeline with the preset applied rendered
identically to the hand-set one, and clip volumes and track count were kept):
1. `resolve.GetFairlightPresets()`. If it lists `v-ops <preset>` (e.g. `v-ops reels`), run
   `project.ApplyFairlightPresetToCurrentTimeline('v-ops reels')` on the current timeline and go to step 5.
2. If that preset doesn't exist yet (new preset, or new ceiling), make it once: set the limiter as below, then
   Fairlight menu → **Presets Library...** (the window takes ~3 s to appear) → Filter by
   **Fairlight Configuration Presets** → **Save New** → name `v-ops <preset>` → OK. Only that type is what
   `GetFairlightPresets()` lists. The other types (Dynamics, Global Track...) don't apply through the API.
   To set the limiter: on the Fairlight page (`resolve.OpenPage('fairlight')`): the **Mixer** button is top-right
   in the toolbar (not in the Fairlight menu). Double-click A1's **Dynamics** box (the window takes ~2 s to show),
   set the Limiter **Threshold** to the preset's ceiling and switch the Limiter on. Leave Expander and Compressor off.
   Do it yourself with computer use only when the user asks, and only inside that window. To type a value:
   double-click the field, wait for its red edit box, BackSpace it clear, type, Return. Never press Ctrl+A or type
   while the field isn't in edit mode: keys go to the timeline (Ctrl+A selects every clip, digits move the playhead).
   Re-check the edit by API afterwards. Never click on the timeline: it can blade a clip.
Saved so far: `v-ops reels` (A1 Dynamics Limiter on, threshold -6.0 dB, everything else default).

## 5. Verify on Resolve's own render
Quick Export refuses on the Media page, so switch to Edit first. ProRes keeps the audio as PCM.
```python
import time
resolve.OpenPage('edit')
st = project.RenderWithQuickExport('ProRes 422 HQ', {'TargetDir': r'C:\Users\quiel\Projects\v-ops\out\STEM', 'CustomName': 'STEM.polish-check'})
t0 = time.monotonic()
while time.monotonic() - t0 < 100:
    s = project.GetRenderWithQuickExportStatus()
    if s.get('JobStatus') not in ('Rendering', 'Upload Pending', 'Uploading'): break
    time.sleep(1)
result = {'start': st, 'end': s}
```
```bash
"$WHISPERX_PY" scripts/audio_polish.py --verify out/STEM/STEM.polish-check.mov --preset reels
```
**Correction:** Resolve's track limiter shaves ~0.5 dB less loudness than `alimiter` predicts, consistently
(two takes, raw and cleaned). `resolve_limiter_offset_db` in the presets already lowers VOLUMES by that, so the
render should land within ±0.2 LU. If `lufs_correction_db` is beyond ±0.2, add it to every VOLUME, re-render, and
nudge the offset in the presets toward what you measured (it's a new mic or room).
**Peaks:** the Fairlight track limiter has no lookahead (attack min 0.7 ms), so fast transients overshoot
the ceiling for fractions of a millisecond (first take: peaks at -1.9 dBFS with a -6 ceiling, median overshoot
0.23 ms, longest 4.5 ms). That is how the user's manual chain behaves too, so `peak_ok: false` with
sub-5 ms overshoots is expected: report it, don't hide it. If the user wants a true brickwall at the ceiling,
that needs a lookahead limiter after it (not set up yet).
Report the preset, gain, correction, lifted pieces, and the measured LUFS, peak and overshoot lengths.

## Status: provisional numbers, review on the first real video
Built and verified end to end on 2026-12-13, but only on an improvised test take (one iPhone clip, cut by hand,
then cleaned with audio-enhance). The user approved the cleaned sound by ear. These are **starting points, not settled
taste**. Expect a different mic on the next video. On the first real video:
1. Run the full chain (audio-enhance → this skill) with `reels`, then let the user listen before changing anything.
2. Review with the user: the -17 LUFS target and the -6 ceiling. At -17 the limiter only catches transients (it took
   0.1–0.2 LU). If "saturated" means audible limiting, a hotter target into the same ceiling is the lever.
   Also decide whether the sub-5 ms peak overshoots are acceptable, or whether to add a lookahead brickwall
   (the user said not yet).
3. Re-check the `resolve_limiter_offset_db` calibration (0.5 dB on this take) from verify's `lufs_correction_db`.
4. `explainer` (second-voice lift) and `long-form` are untested on real material.
Write whatever the user settles on into the presets and the "My audio taste" rules in CLAUDE.md as general
rules, and update or remove this section.

Results on the test take, for comparison: raw speech -21.1 LUFS; cleaned -21.4; gain +4.6 dB → -17.0 LUFS,
-1.7 dBFS peaks (288 overshoots, longest 2.8 ms) through the `v-ops reels` limiter.

## Facts learned the hard way
- `TimelineItem.AnalyzeAudioLevels('EBU R128')` includes clip volume but **ignores clip and track FX**:
  use it for pre-limiter checks only.
- `AddRenderJob()` + `StartRendering()` with `SetCurrentRenderFormatAndCodec('wav', ...)` fails from scripting
  in 21.2.1.7; Quick Export works.
- The pre-limiter prediction (kept speech + gain) matched Resolve's render to 0.0 LU on the first take.
- The A1 Dynamics Limiter defaults to off at -21 dB with a 0.71 ms attack. Its settings stay with the timeline.
