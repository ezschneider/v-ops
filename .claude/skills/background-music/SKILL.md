---
name: background-music
description: Put background music under a cut in DaVinci Resolve - find a free-licensed track on YouTube that fits the video's vibe (licence read, never trusted from the title), download it with yt-dlp, cut the section that builds through the video, fade it, and set it a measured 15 LU under the voice on a "Music" track, verified on a render. Use when the user asks for background music, a soundtrack, a song, "trilha", "música de fundo" or a music bed, usually after sound-design (edit-video step 7).
---

# Background music: a free-licensed track, measured under the voice

The chain: **YouTube search → licence check → yt-dlp MP3 → section cut to the timeline's length + fades →
clip gain solved from the voice target → A-track named `Music`**. The voice, its limiter, the SFX and the cut are
never touched. Run from the repo root in Git Bash after `source scripts/env.sh`. Music files, sections and
licence notes live in `out/music/` and are never committed or shared.

## Preset (`scripts/music_presets.json`)
| preset | level | fades | for |
|---|---|---|---|
| `reels` (default) | **-15 LU under the voice** (-32 LUFS against a -17 voice) | 0.3 s in, 2.5 s out | vertical talking head |
| `explainer` | -18 LU under | 0.5 s in, 2.5 s out | denser talk, second voice (untested) |
`rel_lu` is the music section's integrated loudness (BS.1770) relative to the audio preset's voice target. The clip
gain is solved from that on every video, never a fixed number (tracks are mastered at very different levels).

## 1. Find a track the licence allows (`yt-dlp`, no browser needed)
```bash
yt-dlp --flat-playlist --print "%(id)s | %(duration_string)s | %(channel)s | %(title)s" "ytsearch8:<query>"
yt-dlp --skip-download --print description "https://www.youtube.com/watch?v=<id>"
```
Query by the video's vibe (e.g. nature explainer: "Audio Library inspiring acoustic nature documentary").
"No copyright" in a title means nothing: **read the licence in the description**.
- OK: Audio Library tracks under the **freetouse.com** licence (free for the user's own videos, monetized too,
  credit required; **not** for sponsored / brand videos), CC BY (credit), CC0.
- Not OK: **CC BY-ND** (syncing music to video counts as an adaptation, which ND forbids), tracks that need a sign-up
  to clear Content ID claims (Infraction / inaudio), "premium" tracks with no stated licence, anything unclear.
- Prefer 2-3 min tracks with a described structure (calm opening, build, drop) over hour-long compilations.
If the video is sponsored or for a brand, say so to the user: the free licences above don't cover it.

## 2. Download
```bash
mkdir -p out/music
yt-dlp -q --no-playlist -x --audio-format mp3 --audio-quality 0 --ffmpeg-location "$FFMPEG_BIN" \
  -o "out/music/<Artist> - <Title>.%(ext)s" "https://www.youtube.com/watch?v=<id>"
```
Then write `out/music/<Artist> - <Title>.license.txt`: source URL, download date, licence (with its limits) and the
exact credit lines the description asks for. yt-dlp is a uv tool (`uv tool install yt-dlp`; `uv tool upgrade
yt-dlp` when YouTube breaks it). Its "no JS runtime" warning is harmless so far; add
`--js-runtimes node:"$NODE_BIN/node.exe"` if formats go missing.

## 3. Pick the section and prepare the bed
```bash
"$WHISPERX_PY" scripts/music_bed.py map "out/music/<Artist> - <Title>.mp3"     # 3 s loudness per second
"$WHISPERX_PY" scripts/music_bed.py prepare STEM "out/music/<Artist> - <Title>.mp3" --start S [--preset reels]
```
Read the map for the track's shape (quiet intro, build, dips, full sections). Choose `--start` so the video rides a
build and its last ~2.5 s (the fade-out) land where the track itself drops: the end then feels intentional.
`prepare` needs `out/STEM/STEM.timeline.json` (graphics-captions step 1; re-dump it if the cut changed). It writes
`out/STEM/STEM.music.wav` (exact timeline length, faded, 48 kHz 24-bit) and `out/STEM/STEM.music.json` with `gain_db`.
Its loudness meter matched ffmpeg `ebur128` to 0.1 LU.

## 4. Lay it in Resolve (`run_script`)
```python
FILE = r"C:\Users\quiel\Projects\v-ops\out\STEM\STEM.music.wav"
FRAMES, GAIN = ..., ...          # from out/STEM/STEM.music.json: frames, gain_db
tl = project.GetCurrentTimeline(); mp = project.GetMediaPool(); t0 = tl.GetStartFrame()
root = mp.GetRootFolder()
b = next((f for f in root.GetSubFolderList() if f.GetName() == "Music"), None) or mp.AddSubFolder(root, "Music")
mp.SetCurrentFolder(b)
name = FILE.split("\\")[-1]
old_clip = next((c for c in b.GetClipList() if c.GetName() == name), None)
if old_clip: mp.DeleteClips([old_clip])          # re-prepared file: re-import so Resolve reads the new audio
clip = mp.ImportMedia([FILE])[0]
names = {tl.GetTrackName("audio", i): i for i in range(1, tl.GetTrackCount("audio") + 1)}
if "Music" in names:
    ti = names["Music"]
    old = tl.GetItemListInTrack("audio", ti)
    if old: tl.DeleteClips(old, False)
else:
    tl.AddTrack("audio", "stereo"); ti = tl.GetTrackCount("audio"); tl.SetTrackName("audio", ti, "Music")
it = mp.AppendToTimeline([{"mediaPoolItem": clip, "startFrame": 0, "endFrame": FRAMES, "trackIndex": ti,
                           "recordFrame": t0, "mediaType": 2}])[0]
it.SetProperty("AudioVolume", GAIN)
result = {"track": ti, "start": it.GetStart() - t0, "dur": it.GetDuration(),
          "vol": it.GetProperty("AudioVolume"), "saved": resolve.GetProjectManager().SaveProject()}
```
The Music track is always found **by name**, so it can sit after any number of SFX lanes. Expect `start` 0 and
`dur` = FRAMES.

## 5. Verify on Resolve's render
Quick Export as in audio-polish step 5 with `CustomName: STEM.music-check`. Then, against a render of the same
timeline without the music (the sound-design check `STEM.sfx-check.mov`, or mute `Music` and render once):
```bash
"$WHISPERX_PY" scripts/music_bed.py verify out/STEM/STEM.music-check.mov STEM --ref out/STEM/STEM.sfx-check.mov
ffmpeg -nostats -i out/STEM/STEM.music-check.mov -vn -af ebur128=peak=true -f null - 2>&1 | grep -E "^\s+(I|Peak):" | tail -2
```
render - reference = the music as Resolve played it. Expect `music_lufs` within 0.2 LU of planned, `sync_ms` 0,
`mix_peak_dbfs` equal to the reference's, and the full mix's integrated loudness up by ~0.1 LU at most.

## 6. Report
Track, artist, why it fits, the section used, the level, the verify numbers, and **the credit lines to paste in
the video description** (from the .license.txt), plus the licence's limits (e.g. not for sponsored videos).

## Status
Approved by the user by ear on the test take (2026-12-13): "Geography" by Aylex (Audio Library, freetouse.com
licence), 5.5 s in, -15 LU under the voice. Measured: -32.0 LUFS music, full mix -16.9 LUFS, peak unchanged.
Not yet tried: ducking under speech (not needed at -15 LU with tight jump cuts), `explainer`, long-form videos
(a track shorter than the video would need a loop or a second track).
