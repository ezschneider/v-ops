---
name: export-video
description: Export the finished cut from DaVinci Resolve as upload-ready files - Resolve renders one ProRes master, ffmpeg encodes each platform target at fixed numbers (YouTube long-form 4K, 1080x1920 for Reels/TikTok/Shorts, optional 2160x3840 Shorts), verifies every file, names it and copies it to Downloads. Flags for an ad cut (music muted) and 4K Shorts. Use when the user asks to export, render, deliver, "exportar", or get the final video / file to upload, usually as the last step.
---

# Export: one ProRes master from Resolve, platform files from ffmpeg

Run last, after the cut, color, graphics, audio, SFX and music are on the timeline (edit-video step 9). Wait for the user to say go.
Run from the repo root in Git Bash after `source scripts/env.sh`. `STEM` is the clip stem. Nothing here is committed.

Why two encoders: Quick Export is the only render path that works from scripting (`AddRenderJob`/`StartRendering`
fails in 21.2.1.7), and its API takes only a folder and a name, not size or bitrate. So Resolve renders a
ProRes 422 HQ master at timeline size with PCM audio (near-lossless, one generation), and `scripts/export.py`
encodes every target from it with the numbers in `scripts/export_presets.json`.

## Targets (`scripts/export_presets.json`)
| target | size | video, up to 30 fps / 48-60 fps | picked when |
|---|---|---|---|
| `long` | 3840x2160 | 50 / 80 Mbps | landscape master (1080p timelines get upscaled) |
| `vertical` | 1080x1920 | 14 / 22 Mbps | portrait master (720x1280 iPhone gets upscaled) |
| `shorts4k` | 2160x3840 | 45 / 68 Mbps | portrait master with `--4k` |

All targets: H.264 High, yuv420p, 2-pass VBR capped at 1.5x the bitrate, closed GOP of half the frame rate, 2 B-frames,
BT.709 primaries/transfer/matrix with limited range (matches the project's Rec.709 Gamma 2.4 output), Lanczos
upscale, MP4 with faststart. Audio: AAC-LC 384 kbps, 48 kHz stereo from the master's PCM, level untouched.
The frame rate always stays the timeline's. The script refuses a target with a different shape (no silent crop or pad):
a 16:9 file from a vertical timeline needs a reframed timeline first.
Why these numbers: YouTube asks for 35-45 Mbps (4K, ≤30 fps) / 53-68 Mbps (48-60 fps), VBR, closed GOP, BT.709,
AAC 384k stereo 48 kHz. Uploading 4K makes YouTube serve the VP9/AV1 encode even for 1080p viewers. Meta and TikTok
re-encode everything, and 1080x1920 at 14 Mbps is above what they keep. Tune the presets, not one-off numbers.

## 1. Render the master (`run_script`)
Quick Export refuses on the Media page. For an ad cut (`--ad`) also render with the `Music` track muted:
free music licences don't cover sponsored or brand videos. The SFX are ours, so they stay in.
```python
import time
STEM, AD = 'STEM', False
resolve.OpenPage('edit')
tl = project.GetCurrentTimeline()
mi = [tl.GetTrackName('audio', i) for i in range(1, tl.GetTrackCount('audio') + 1)]
mi = mi.index('Music') + 1 if 'Music' in mi else None
off = [f'{k}{i}' for k in ('video', 'audio') for i in range(1, tl.GetTrackCount(k) + 1) if not tl.GetIsTrackEnabled(k, i)]
if AD and mi: tl.SetTrackEnable('audio', mi, False)
try:
    st = project.RenderWithQuickExport('ProRes 422 HQ', {'TargetDir': rf'C:\Users\quiel\Projects\v-ops\out\{STEM}\export',
                                                        'CustomName': f"{STEM}.master{'-ad' if AD else ''}"})
    t0 = time.monotonic()
    while time.monotonic() - t0 < 580:
        s = project.GetRenderWithQuickExportStatus()
        if s.get('JobStatus') not in ('Rendering', 'Upload Pending', 'Uploading'): break
        time.sleep(1)
finally:
    if AD and mi: tl.SetTrackEnable('audio', mi, True)
result = {'end': s, 'disabled_tracks': off, 'timeline': tl.GetName()}
```
Use `timeout=600`. If `disabled_tracks` isn't empty, tell the user: a muted track is not in the export.
ProRes renders fast (a 43 s 720x1280 cut took 5.5 s).

## 2. Encode, verify, name, copy to Downloads
```bash
"$WHISPERX_PY" scripts/export.py out/STEM/export/STEM.master.mov --name "Video title"           # vertical (or long)
"$WHISPERX_PY" scripts/export.py out/STEM/export/STEM.master.mov --name "Video title" --4k      # + 2160x3840 Shorts
"$WHISPERX_PY" scripts/export.py out/STEM/export/STEM.master-ad.mov --name "Video title" --ad   # ad cut, files end in _ad
```
Ask the user for the title if they haven't given one (else it falls back to the stem). Files are
`<title-slug>_<target>_<WxH>[_ad].mp4` in `out/STEM/export/`, copied to `%USERPROFILE%\Downloads` only when they pass.
`--gpu` uses NVENC (p7, multipass): about 7x faster, a little less quality per bit. Default is x264 `slow`, which
took 2 min 17 s for 1080x1920 + 2160x3840 of a 43 s cut on 24 cores. Use `--gpu` for long videos the user wants fast.

Every file is checked against the master: size, H.264 High/yuv420p, frame rate, exact frame count, BT.709 tags
and tv range, AAC 48 kHz, video bitrate within -15/+10 % of target, integrated loudness within 0.3 LU.
A failed file is not copied and the script exits non-zero. Report each file's name, size (MB), bitrate,
LUFS and true peak, and remind the user of the music credit lines in `out/music/` for the description
(none needed for the `_ad` files).

## Facts learned
- First test (2026-12-13, 720x1280 30 fps test take): both targets landed at the exact frame count (1288),
  -16.9 LUFS / -1.7 dBTP like the master, x264 bitrates within 0.4 % of target.
- The ad master differs from the normal one by exactly the music bed (-32 LUFS difference signal), so
  `SetTrackEnable` on `Music` really removes it from Quick Export.
- Quick Export's ProRes master carries bt709 tags, 10-bit 4:2:2 and PCM 16-bit 48 kHz.
