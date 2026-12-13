# v-ops

**Claude as the video editor.** Hand it a raw talking-head clip and say *"edit this video"*: it transcribes the
footage, cuts it in your style, grades it, adds captions, graphics, sound effects and music, and exports
upload-ready files. Everything lands on a real DaVinci Resolve timeline as trimmable clips. You approve the cut and
say go. Everything else is checked by measurement.

v-ops is a [Claude Code](https://claude.com/claude-code) project: the "program" is a set of skills
(`.claude/skills/`) plus the Python scripts they run (`scripts/`), with your editing taste written in `CLAUDE.md`
and the presets.

## The pipeline

```mermaid
flowchart LR
  raw[Raw footage] --> intake[01 Intake] --> cut[02 AI cut] --> proof{{proof gate}}
  proof --> grade[03 Grade<br/>camera only] --> plan[04a Plan] --> build[04b Build] --> qa{{QA gate}}
  qa -- defects --> build
  qa --> clean[05 Voice cleanup<br/>opt-in] --> levels[05 Levels] --> sfx[05 SFX] --> music[05 Music]
  music --> review([06 Review: you]) --> export[07 Export] --> final{{final gate}} --> dl[Downloads]
```

| step | skill | what it does | checked by |
|---|---|---|---|
| 01-02 | `rough-cut` | WhisperX transcript, tight jump cuts (every pause ≥ 0.35 s, inhales cut, last clean take), built in Resolve | every clip frame-exact on V1/A1 |
| 03 | `color-grade` | a look LUT generated from code, on one color group's Post-Clip node | Resolve's frame vs the LUT math |
| 04 | `graphics-captions` | word-synced captions, name tags, stat cards (HyperFrames → transparent ProRes 4444 on V2) | `pipeline.py gate graphics` + frames from Resolve |
| 05 | `audio-enhance` | ClearerVoice removes buzz, rumble and echo (opt-in) | noise floor, SNR, speech level |
| 05 | `audio-polish` | measured clip gain into a hard limiter (default -17 LUFS into -6 dBFS) | loudness on Resolve's render |
| 05 | `sound-design` | SFX synthesized from code, cued to the graphics | sync and level on the render |
| 05 | `background-music` | a free-licensed track, licence read, 15 LU under the voice | loudness and sync on the render |
| 06 | you | watch the timeline, say go (or trim / give notes) | |
| 07 | `export-video` | ProRes master from Resolve, H.264 platform files from ffmpeg | `pipeline.py gate final` |

`edit-video` is the conductor: it runs the steps in order, keeps a resumable ledger per clip
(`out/<stem>/<stem>.pipeline.json`, via `scripts/pipeline.py`), and stops after a step fails twice.

## Editing a new video

1. Open a **new chat** in this folder (Claude Code, Code tab or CLI). One chat per video keeps it short. The ledger
   holds the state, so nothing from an earlier chat is needed.
2. Make sure DaVinci Resolve is open (Claude can launch it).
3. Say: *"edit this video: C:\path\to\clip.mp4"*. Optional: "it's an explainer", "long-form", "lo-fi TikTok",
   "it's a screen recording", "straight to the timeline", "clean the audio".
4. **Checkpoint 1:** Claude shows the cut (kept / dropped lines) and offers the voice cleanup. Answer once.
5. Claude builds everything, one step at a time, with a one-line update per step.
6. **Checkpoint 2:** a short report (length, grade, callouts, loudness, SFX, music + credit lines). Then:
   - **"go"** (plus a title, `4K`, `ad cut` if you want) → exports land in your Downloads.
   - **trim the timeline in Resolve** and say so → Claude measures your trims, rebuilds graphics and sound on the
     new cut, and reviews again.
   - **give notes** ("music lower", "smaller captions") → fixed, rebuilt from that step, reviewed again.

Stopped halfway? In any chat: *"continue the edit of IMG_1234"*. The ledger says where it stands
(`pipeline.py status IMG_1234`).

Already started a video in Resolve? Say *"finish my timeline `<name>` in project `<project>`: add captions,
sound and music"* (or whichever steps are left). Claude duplicates your timeline and works only on the copy,
reads what you already did, and runs the remaining steps. Your own cut is never re-cut. Captions need a
timeline cut from one source clip.

## How your taste changes

Your taste is code and config, never memory: the "My … taste" sections of `CLAUDE.md`, the presets in
`scripts/*_presets.json`, and the styles in `graphics-styles/`.

- Claude **never changes a default on its own.** After your trims or notes, it sorts each change into a one-off
  (just this video) or a rule (every video). It proposes each rule as *file, setting, old → new, why* and asks
  "make this the default?".
- On yes, it updates the preset or style plus the matching taste section, then offers to commit. One-offs stay in
  that video's timeline.
- Settings marked *provisional* in `CLAUDE.md` (audio, color, graphics, sound) are raised at the review of the
  first real video.

## Requirements

Windows 11 with Git Bash (no WSL, no Docker), [Claude Code](https://claude.com/claude-code), DaVinci Resolve Studio
21.2+ (its built-in MCP connector, `.mcp.json`), an NVIDIA GPU (CUDA; CPU works, slower), ffmpeg 9.x, Node 26,
[uv](https://docs.astral.sh/uv/), yt-dlp, and the [HyperFrames](https://github.com/heygen-com/hyperframes)
skills installed globally. The exact versions, venvs and model caches are listed in `CLAUDE.md` → *Environment*.
Paths are set in `scripts/env.sh`; edit it for another machine.

## Layout

```
.claude/skills/     one skill per step + edit-video (the conductor)
scripts/            the code the skills run, presets (*_presets.json), env.sh
graphics-styles/    caption / callout looks (one folder per style)
CLAUDE.md           environment, workflow and your taste (read by Claude every session)
raw/                clips (copied in, never moved)
transcript/         words + cut list per clip
out/<clip>/         one folder per video: ledger, overlays, WAVs, graphics/, export/
out/sfx/ out/music/ shared SFX pack and music library
                    (raw/, transcript/ and out/ are gitignored)
```

Only the agent setup is committed. Media, transcripts, renders and anything named after a clip stay local.

## License

[MIT](LICENSE) for the code, skills and styles in this repository. Third-party tools keep their own licences:
WhisperX (BSD-2-Clause), ClearerVoice-Studio (Apache-2.0), HyperFrames (Apache-2.0), DaVinci Resolve
(proprietary, Blackmagic Design). Music found by the `background-music` skill comes with its own licence and credit
lines (saved in `out/music/`). The free ones usually exclude sponsored and brand videos.
