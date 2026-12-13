---
name: rough-cut
description: Rough-cut a raw talking-head clip into DaVinci Resolve in the user's editing style (tight jump cuts, breaths removed, last good take). Use when the user gives a video file (or a clip in raw/) and asks for a rough cut, to cut pauses/retakes/mistakes, or to "put it on the timeline". Also use after the user hand-adjusts a rough cut, to learn from their trims.
---

# Rough cut: raw clip to Resolve timeline

Run everything from the repo root in Git Bash, starting with `source scripts/env.sh`. Use `$WHISPERX_PY` for Python. `CLIP` below is the file stem (e.g. `IMG_1234`). Nothing produced here is committed (see CLAUDE.md, "What goes in git").

## 1. Bring the clip in
```bash
cp -n "/c/path/to/CLIP.mp4" raw/          # copy, never move
ffprobe -v error -show_entries stream=codec_type,width,height,r_frame_rate:format=duration -of json raw/CLIP.mp4
```
Note the size and `r_frame_rate`. The timeline must match both.

## 2. Transcribe (once per clip; ~30 s on the GPU for 90 s of footage)
```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # only when the language's models are cached (pt is)
"$WHISPERX_PY" scripts/transcribe.py raw/CLIP.mp4 --lang pt    # -> transcript/CLIP.words.json, out/CLIP/CLIP_16k.wav
```
For a new language, drop the offline vars, run it in the background, and if the aligner download stalls, use `scripts/fetch_align_model.py <lang>`.

## 3. Propose the cut
```bash
"$WHISPERX_PY" scripts/propose_cuts.py raw/CLIP.mp4             # numbered pieces -> transcript/CLIP.cuts.json + SPANS
"$WHISPERX_PY" scripts/propose_cuts.py raw/CLIP.mp4 --drop 3,4  # same numbering, pieces dropped
```
The script encodes the user's taste, calibrated against their own trims to within about 1 frame on heads:
- Splits on every pause ≥ 0.35 s (10 ms RMS envelope, −35 dB), between and inside sentences.
- **Head** = 0.07 s before the first word's sound. It's anchored on the WhisperX word start, so the **inhale before a phrase is cut**.
- **Tail** = 0.15 s after the last sound. WhisperX word ends are unreliable (they swallow silence), so tails come from the envelope.
- Sound with no transcribed words (breaths, clicks, murmurs) is dropped.

Then **edit like an editor** from the numbered list:
- **Retakes:** if a line or its opening repeats, keep the **last complete, clean take** and `--drop` the earlier ones, including false starts and lines abandoned halfway.
- **Off-script:** drop chatter before or after the script ("só pra testar", "vai", "de novo"). WhisperX VAD often drops quiet speech. If a word-less sound lasts ≥ 1 s, re-transcribe that range with `faster_whisper` and `vad_filter=False` to see what it is. Ignore one-word hallucinations like "Obrigado." in near-silence.
- Keep the speaker's voice and personality. Never reorder or rewrite.
- Show the kept and dropped list. If the user said to put the cut straight on the timeline, build first and show the list after; otherwise wait for approval.

## 4. Build in Resolve
If Resolve isn't running, call `launch_resolve`. It opens on "Untitled Project": load `v-ops` (the test project) and never save the untitled one. Never touch projects with other work.

`run_script` is sandboxed, so paste the `SPANS` line from step 3 as a literal:
```python
PATH = r'C:\Users\quiel\Projects\v-ops\raw\CLIP.mp4'
NAME = 'CLIP rough cut'
SPANS = [...]
FPS, W, H = '30', '720', '1280'   # from ffprobe

pm = resolve.GetProjectManager()
if pm.GetCurrentProject().GetName() != 'v-ops':
    assert pm.LoadProject('v-ops')
project = pm.GetCurrentProject()
pool = project.GetMediaPool()
if project.GetTimelineCount() == 0:   # rate can only change while the project has no timelines
    for k, v in (('timelineFrameRate', FPS), ('timelineResolutionWidth', W), ('timelineResolutionHeight', H)):
        assert project.SetSetting(k, v), k
assert float(project.GetSetting('timelineFrameRate')) == float(FPS), 'rate differs: make a new named project'
names = [project.GetTimelineByIndex(i).GetName() for i in range(1, project.GetTimelineCount() + 1)]
assert NAME not in names, 'timeline name taken: add a suffix such as v2'
folder = pool.GetRootFolder(); pool.SetCurrentFolder(folder)
pool.ImportMedia([PATH])
norm = lambda p: (p or '').replace('/', '\\').lower()
clip = [c for c in folder.GetClipList() if norm(c.GetClipProperty('File Path')) == norm(PATH)][0]
tl = pool.CreateEmptyTimeline(NAME); assert tl
project.SetCurrentTimeline(tl)
items = pool.AppendToTimeline([{'mediaPoolItem': clip, 'startFrame': s, 'endFrame': e} for s, e in SPANS])
result = {'appended': len(items or []), 'saved': pm.SaveProject()}
```
Rules: ONE `AppendToTimeline` call; `endFrame` is exclusive; no `recordFrame`; never `CreateTimelineFromClips`.

## 5. Verify frame for frame
`describe_timeline` is broken in 21.2.1.7. Use the API:
```python
SPANS = [...]
tl = project.GetCurrentTimeline(); t0 = tl.GetStartFrame()
out = {}
for kind in ('video', 'audio'):
    its = tl.GetItemListInTrack(kind, 1)
    rec = [(i.GetStart() - t0, i.GetEnd() - t0) for i in its]
    out[kind] = {'count': len(its) == len(SPANS),
                 'src': [(i.GetSourceStartFrame(), i.GetSourceEndFrame()) for i in its] == SPANS,
                 'lengths': [b - a for a, b in rec] == [e - s for s, e in SPANS],
                 'contiguous': rec[0][0] == 0 and all(rec[k][1] == rec[k + 1][0] for k in range(len(rec) - 1)),
                 'total': rec[-1][1] == sum(e - s for s, e in SPANS)}
result = out
```
Every value must be `True` on V1 and A1. Report the pieces kept and dropped, the length against the raw, and the timeline name.

## 6. Learn from the user's trims (whenever they adjust a cut by hand)
1. Read their timeline: for each item on V1, `GetSourceStartFrame()` / `GetSourceEndFrame()`.
2. Pair it piece by piece with the SPANS you built. Per cut, measure head = (their start − first-sound onset) and tail = (their end − last-sound offset), using the 10 ms envelope from `propose_cuts.py` (`envelope()`).
3. Look for patterns: consistent head/tail offsets, breaths removed, pieces merged or dropped, pauses restored. Weigh cuts they actively changed above ones they left alone.
4. Re-run `propose_cuts.py` with candidate `--head/--tail/--thresh/--min-gap` and score its frame error against their edit. Update the defaults at the top of `scripts/propose_cuts.py`, the "My editing taste" rules in `CLAUDE.md`, and this skill if a rule changes. Write general rules, never notes about one clip.

History: 2026-12-13, first calibration against the user's hand trims of an 18-piece cut. Heads went from 0.08 s before the silence-detect edge (which kept inhales) to 0.07 s before the word onset. Tails went from silence edge + 0.12 s to envelope offset + 0.15 s. Result: within 1 frame on heads and about 3 frames on tails, and 1252 against their 1288 frames in total (the first proposal had 1397).

## What this does NOT do
No color grade, captions, graphics, music or sound design, no J/L cuts. Loudness and limiting are the `audio-polish` skill. Pause detection is loudness-based, so a soft word ending can get clipped. Watch the cut back and trim in Resolve; every cut is a real edit point.
