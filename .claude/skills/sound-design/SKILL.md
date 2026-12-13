---
name: sound-design
description: Add sound effects and background music to a cut in DaVinci Resolve. Effects are synced to the graphics overlay - whooshes and pops on name tags, riser + ding on stat cards, soft ticks on caption groups. The SFX pack is synthesized from code (no downloads) and laid on "SFX" audio tracks as separate clips, each at a measured gain under the voice. Music is a free-licensed track (YouTube via yt-dlp) cut to length, faded and set a measured 15 LU under the voice on a "Music" track. Use when the user asks for sound effects, SFX, sound design, whooshes, pops, "efeitos sonoros", background music, "trilha", or to make the graphics "sound", usually right after graphics-captions.
---

# Sound design: a code-built SFX pack, cued to the graphics

The chain: **graphics events → cues (sound, frame, gain) → SFX clips on A2+ ("SFX 1", "SFX 2", ...)**. The voice
(A1, with its limiter) and the cut are never touched. Run from the repo root in Git Bash after
`source scripts/env.sh`. Nothing produced here is committed: the WAVs are build output, like the LUTs.

## The pack (`scripts/sound_design.py`, pack `v1`)
Every sound is a seeded numpy/scipy function, 48 kHz 24-bit stereo, peak -1 dBFS, padded to whole frames.
Each has an **anchor** (the instant it lands) and its loudest momentary loudness (BS.1770, 400 ms) in `pack.json`.
| sound | what | anchor |
|---|---|---|
| `whoosh_in` | noise band gliding 260 Hz → 3.2 kHz, swells to the anchor, drifts L → R | 0.30 s (the swell's peak) |
| `whoosh_out` | short downward sweep, front-loaded | 0 (start) |
| `pop` | bubble pop: sine 1100 → 320 Hz in 45 ms + 1 ms click | 0 |
| `tick` | soft UI tick: 2.2 kHz blip + high flick, < 40 ms | 0 |
| `riser` | 3-harmonic tone 220 → 880 Hz with flutter + rising air; stops dead at the anchor | 0.70 s (end) |
| `ding` | C6 bell (inharmonic partials), ~1 s ring | 0 |
| `hit` | low cinematic hit 75 → 42 Hz + thump (not cued by default; for openings / big reveals) | 0 |
New sounds = new functions (add to `SOUNDS`); a changed sound = a new pack name if the old one should stay
reproducible. Never hand-edit the WAVs.

## Presets (`scripts/sfx_presets.json`)
A preset maps graphics events to sounds: per callout kind a list of `{sound, at, rel_lu}` (`at` after the
callout's start, or before its end with `from_end`), plus an optional caption-group sound and opening sounds.
`rel_lu` = the sound's loudest momentary loudness relative to the **voice target** of the audio preset
(`audio_presets.json`, -17 LUFS for reels). Gains are solved from that, never fixed numbers.
- `reels` (default): tag = whoosh_in (lands as the pill arrives, +0.18 s) + pop (+0.15 s, the dot) + whoosh_out
  (as it leaves); stat = whoosh_in + riser (lands with the count, +0.80 s) + ding (+0.80 s) + whoosh_out;
  a tick on each caption group (-22 LU), none within 0.5 s of a callout.
- `minimal`: callouts only, quieter, no ticks.
The anchor times follow the `_base` templates' GSAP timings (tag pill 0.40 s back.out, dot at 0.15 s; stat count
0.1 → 0.8 s; exits at dur - 0.32 s). If a style changes those, change the preset's `at`, not the code.

## 1. Events
`graphics.py build STEM` writes `out/graphics/STEM/events.json` (caption groups and callouts in timeline
seconds). It is rebuilt from the live timeline (graphics-captions step 1), so run that first if the cut changed.

## 2. Pack and cues
```bash
"$WHISPERX_PY" scripts/sound_design.py pack                       # once per pack -> out/sfx/v1/
"$WHISPERX_PY" scripts/sound_design.py cues STEM [--preset reels] # -> out/STEM.sfx.json, out/STEM.sfx.wav, LANES + CUES
```
Cues are spread over lanes (a Resolve track can't hold overlapping clips): first free lane wins, usually 2.
`out/STEM.sfx.wav` is the SFX bed alone, for listening and for the verify step.

## 3. Lay it in Resolve (`run_script`, paste LANES and CUES)
```python
PACK = r"C:\Users\quiel\Projects\v-ops\out\sfx\v1"
LANES = ...; CUES = [...]   # [sound, lane, record, start, end, gain_db]
tl = project.GetCurrentTimeline(); mp = project.GetMediaPool(); t0 = tl.GetStartFrame()
root = mp.GetRootFolder()
b = next((f for f in root.GetSubFolderList() if f.GetName() == "SFX v1"), None) or mp.AddSubFolder(root, "SFX v1")
mp.SetCurrentFolder(b)
have = {c.GetName(): c for c in b.GetClipList()}
names = sorted({c[0] for c in CUES})
need = [PACK + "\\" + n + ".wav" for n in names if n + ".wav" not in have]
if need:
    for c in mp.ImportMedia(need): have[c.GetName()] = c
clips = {n: have[n + ".wav"] for n in names}
while tl.GetTrackCount("audio") < 1 + LANES: tl.AddTrack("audio", "stereo")
for k in range(LANES):
    nm = tl.GetTrackName("audio", 2 + k)
    assert nm.startswith("SFX") or nm.startswith("Audio"), f"A{2+k} is {nm!r}: move it or add SFX lanes after it"
    tl.SetTrackName("audio", 2 + k, f"SFX {k+1}")
    old = tl.GetItemListInTrack("audio", 2 + k)
    if old: tl.DeleteClips(old, False)
mp.AppendToTimeline([{"mediaPoolItem": clips[s], "startFrame": a, "endFrame": e, "trackIndex": 1 + lane,
                      "recordFrame": t0 + rec, "mediaType": 2} for s, lane, rec, a, e, g in CUES])
```
Then read every item on the SFX tracks back, match it to its cue by (track, start), check name and duration,
and `SetProperty("AudioVolume", gain_db)` on it; save the project. Each effect stays its own clip with its own
gain, so the user can nudge, move or delete any one. Re-running clears the SFX tracks first. If a re-cut leaves
fewer lanes, delete the extra SFX tracks' clips too.

## 4. Verify on Resolve's render
Quick Export as in audio-polish step 5 (`CustomName: STEM.sfx-check`). Then, with a render of the same timeline
**without** the SFX (e.g. `STEM.polish-check.mov`, or mute the SFX tracks and render once):
```bash
"$WHISPERX_PY" scripts/sound_design.py verify out/STEM.sfx-check.mov STEM --voice-ref out/STEM.polish-check.mov
```
render - voice = what the SFX tracks played. Expect: `worst_sync_ms` 0, levels within ~0.2 dB of the plan
(2-frame ticks come out 0.4-0.8 dB quieter), `residual_outside_cues_dbfs` around -240 (the voice is untouched),
and `mix_peak_dbfs` not above the voice's own peak. If the voice reference is stale (audio changed since), the
residual outside cues is not silent: re-render the reference.

## 5. Background music (`scripts/music_bed.py`, presets `scripts/music_presets.json`)
1. **Find a track whose licence allows it.** Search with `yt-dlp --flat-playlist --print "%(id)s | %(duration_string)s |
   %(channel)s | %(title)s" "ytsearch8:<query>"`, then read each description (`--skip-download --print description`).
   "No copyright" in a title means nothing: read the licence. OK: Audio Library tracks under the freetouse.com
   licence (free for the user's own videos incl. monetized, credit required; **not** sponsored/brand videos), CC BY,
   CC0. **Not OK:** CC BY-ND (syncing music to video counts as an adaptation), tracks needing a sign-up to clear
   claims (Infraction/inaudio), "premium" tracks without a stated licence. Fit the vibe of the video.
2. **Download** to `out/music/` (gitignored; the file is never committed or shared):
   `yt-dlp --no-playlist -x --audio-format mp3 --audio-quality 0 --ffmpeg-location "$FFMPEG_BIN" -o "out/music/<Artist> - <Title>.%(ext)s" <url>`
   and write `out/music/<Artist> - <Title>.license.txt` with the source, licence and the credit line to paste.
   yt-dlp is a uv tool (`uv tool install yt-dlp`). It warns about a missing JS runtime; add
   `--js-runtimes node:"$NODE_BIN/node.exe"` if formats go missing.
3. **Pick the section:** `music_bed.py map <track>` prints 3 s loudness per second. Choose a start so the cut rides
   a build and the end fade lands where the track itself drops. Then
   `music_bed.py prepare STEM <track> --start S` -> `out/music/STEM.music.wav` (timeline length, 0.3 s fade-in,
   2.5 s fade-out) and GAIN in `out/STEM.music.json` (voice target + `rel_lu` - the section's measured LUFS).
4. **Resolve** (`run_script`): import into a `Music` bin; find the audio track **by name** `Music` (clear it) or add
   a stereo track and name it; AppendToTimeline `startFrame 0, endFrame FRAMES, recordFrame t0, mediaType 2`
   on it; `SetProperty("AudioVolume", GAIN)`; save.
5. **Verify:** render, then `music_bed.py verify out/STEM.music-check.mov STEM --ref <render of the same timeline
   without the music>` (e.g. the SFX check). Expect `music_lufs` within 0.2 of planned, `sync_ms` 0, mix peak equal
   to the reference's, and the full mix's integrated loudness up by ~0.1 LU at most.
6. Tell the user the credit line to paste in the description.

## Facts learned the hard way
- `AppendToTimeline` with `mediaType: 2` and `recordFrame` places WAVs frame-exact on a named audio track;
  `startFrame`/`endFrame` are in timeline frames (end exclusive), even for audio-only clips.
- The SFX tracks sit outside A1, so the A1 limiter never touches them. They are tuned to stay under the voice:
  the bed peaks around -11.5 dBFS, the voice at about -1.7.

## Status: first pass, review on the first real video
Pack, timings and levels were set on the test take on 2026-12-13 without the user listening. Review with them:
whether the caption ticks are welcome or busy (`minimal` drops them), the overall SFX level (`rel_lu`), and the
character of each sound. Write what they settle on into CLAUDE.md ("My sound taste") and the presets.
SFX are code-built (reproducible, no licence questions); only music is downloaded.
Music first pass (2026-12-13): "Geography" by Aylex, 0:05.5 in, -15 LU under the voice (-32 LUFS), not yet heard by
the user. Review the level (`rel_lu`) and the kind of music with them.
