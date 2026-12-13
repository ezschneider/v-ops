---
name: audio-enhance
description: Clean a raw talking-head clip's speech (background buzz, hum, fan/AC rumble, hiss and room echo) with ClearerVoice-Studio's MossFormer2_SE_48K, then swap the cleaned audio into the DaVinci Resolve timeline without touching the cut. Use when the user mentions noise, buzz, hum, echo, reverb, "clean" or "enhance" the voice/audio, and as the step before audio-polish (edit-video step 4, opt-in).
---

# Audio enhance: clean speech before the polish

Order: **rough-cut → (grade, graphics) → audio-enhance → audio-polish**. Clean first, because gain and the limiter would
otherwise raise the noise along with the voice, and loudness must be measured on clean speech. After any
enhance run, **redo audio-polish** (the source changed, so the gain has to be measured again).

Run from the repo root in Git Bash after `source scripts/env.sh`. `CLIP` is the clip stem. Nothing here is committed.

## Environment (separate from WhisperX)
- Venv `~/.cache/video-editor/clearvoice-venv` (`$CLEARVOICE_PY`): Python 3.11, torch 2.8.0+cu128 /
  torchaudio 2.8.0 / torchvision 0.23.0 from `https://download.pytorch.org/whl/cu128`, then `clearvoice==0.1.2`.
  Never install clearvoice into the WhisperX venv. If recreating: install the cu128 torch trio first, then clearvoice
  (it accepts the torch already there). uv's cache already holds the torch wheel, so it's quick despite the slow line.
- Checkpoints: `~/.cache/video-editor/clearvoice-models/checkpoints/<model>` (MossFormer2_SE_48K = 212 MB,
  from HF `alibabasglab/MossFormer2_SE_48K`). clearvoice resolves `checkpoints/` from the cwd, and the script chdirs there.

## 1. Enhance (~5 s of GPU for 90 s of audio)
```bash
"$CLEARVOICE_PY" scripts/audio_enhance.py raw/CLIP.mp4              # -> out/CLIP/CLIP.enhanced.{wav,mov,json}
```
- 48 kHz full-band model on a mono downmix. Output is sample-for-sample the source length.
- The `.mov` holds the **original video stream copied** plus the cleaned audio as 24-bit PCM, dual-mono, same timing.
- `--dry 0.15` mixes 15 % of the original back in if the voice sounds too processed or "underwater".
  Default 0.0. Only use it if the user hears artifacts.
- Other models: `--model MossFormerGAN_SE_16K` / `FRCRN_SE_16K` are 16 kHz (they lose the top end), so avoid them for final audio.

## 2. Measure before vs after (always report it)
```bash
"$CLEARVOICE_PY" scripts/audio_enhance.py --report raw/CLIP.mp4 out/CLIP/CLIP.enhanced.mov --spans out/CLIP/CLIP.spans.json
```
(`--spans` from audio-polish step 1 measures the noise in the cut pauses. Without it, the quietest 15 % is used.)
It reports the noise floor, the rumble/mid/hiss bands and hum peaks (50/60 Hz families) in the pauses, the speech
level, and SNR. Speech level should stay within ~0.5 dB. Also check that the speech's tonal balance didn't shift
(bands within ~0.5 dB), and that the echo tail after phrases dropped.
First take (iPhone, room with fan): noise floor -43 → -83 dBFS, rumble 20–300 Hz -44 → -84, echo tail after
phrases -26 → -62 dB under the voice, speech level and tone unchanged (≤ 0.5 dB). No real mains hum: the "buzz" was broadband low rumble.

## 3. Swap it into Resolve (keeps every cut, trim and clip volume)
`run_script`:
```python
NEW = r'C:\Users\quiel\Projects\v-ops\out\CLIP\CLIP.enhanced.mov'
tl = project.GetCurrentTimeline()
def snap():
    a = tl.GetItemListInTrack('audio', 1); v = tl.GetItemListInTrack('video', 1)
    return [[(i.GetSourceStartFrame(), i.GetSourceEndFrame(), i.GetStart(), i.GetEnd()) for i in t] for t in (a, v)]
before = snap()
mp = tl.GetItemListInTrack('audio', 1)[0].GetMediaPoolItem()
old = {k: mp.GetClipProperty(k) for k in ('File Path', 'Frames', 'Start TC')}
ok = mp.ReplaceClip(NEW)
new = {k: mp.GetClipProperty(k) for k in ('File Path', 'Frames', 'Start TC')}
result = {'ok': ok, 'old': old, 'new': new, 'edit_same': snap() == before,
          'frames_same': old['Frames'] == new['Frames'] and old['Start TC'] == new['Start TC'],
          'saved': resolve.GetProjectManager().SaveProject()}
```
`ok`, `edit_same` and `frames_same` must all be `true`. The media pool clip now points at `out/CLIP/CLIP.enhanced.mov`, and
the raw file is untouched. **Don't delete `out/CLIP/CLIP.enhanced.mov` while the project uses it.** To revert, run
`mp.ReplaceClip(r'...\raw\CLIP.mp4')`. ReplaceClip affects every timeline that uses that media pool clip.

## 4. Then run audio-polish from step 1
Dump the spans again (the source path changed), solve, bake, apply the limiter preset if needed, and verify.
On the first take, the cleaned audio landed at -17.0 LUFS after the calibrated offset.

## Not covered
Hum removal beyond what the model does (no notch filters yet: there was no real hum to notch), de-essing, EQ,
and per-speaker cleanup. Resolve's own Voice Isolation (`AudioVoiceIsolationEnabled/Amount`, settable by API) is
an alternative if ClearerVoice ever fails. It isn't compared yet.
