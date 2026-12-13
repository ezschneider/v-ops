# v-ops: AI video editor

I film raw talking-head footage. Claude is the editor: it takes a raw clip to upload-ready files in my editing app (cut, grade, graphics, sound, music, export), in my taste, and stops only where I decide.

## What goes in git
Only the agent setup: `README.md`, `LICENSE`, `CLAUDE.md`, `.claude/` (skills), `.mcp.json`, `scripts/`, `graphics-styles/`, and the ignore files. The repo stays clip-agnostic. Never commit raw media, transcripts, cut lists, renders, logs, or anything named after a specific clip. `raw/`, `transcript/` and `out/` are gitignored except for their `.gitkeep`. My editing taste belongs in this file and the skills, written as general rules, not as notes about one clip.

## Layout
- `.claude/skills/`: one skill per pipeline step, plus `edit-video`, the conductor.
- `scripts/`: the code each skill runs, and its presets (`*_presets.json`). Every script sources `scripts/env.sh` first.
- `graphics-styles/`: caption and callout looks (one folder per style).
- `raw/`: raw clips. Copy them in, never move them.
- `transcript/`: per clip, `<stem>.words.json` (WhisperX words) and `<stem>.cuts.json` (cut list).
- `out/<stem>/`: everything one video's run makes, in one folder (the ledger `<stem>.pipeline.json`, WAVs, overlays, `graphics/`, `export/`). Shared: `out/sfx/` (SFX pack) and `out/music/` (downloaded tracks + licences). Layout in `scripts/paths.py`. Disposable once exported, except what Resolve still uses.
- `vendor/`: cloned reference repos (HyperFrames), not used at run time.

## Environment (Windows 11, Git Bash, never WSL, no Docker)
- Decided 2026-12-11: everything runs natively, without Docker. Editor connectors must reach the host app, and bind mounts break file watching and slow down ffmpeg I/O. uv venvs provide the isolation.
- `scripts/env.sh` is the single source of truth: it sets PATH for ffmpeg and node (winget installs don't reach the shell PATH), `PYTHONUTF8=1`, `HF_HUB_DISABLE_SYMLINKS=1`, `HF_HOME`, and `WHISPERX_PY`.
- HyperFrames (HTML to video) skills are installed globally in `~/.claude/skills` (not in this repo); run its CLI as `node "$HYPERFRAMES_CLI" <cmd>` from the project folder, never bare `npx hyperframes`. Its repo clone is `vendor/hyperframes` (registry blocks to borrow from).
- Tools: yt-dlp (uv tool, `uv tool install yt-dlp`), ffmpeg/ffprobe 9.1 (gyan full build), Node v26.15.0, uv 0.10.0, git 2.53, Python 3.11.14 (uv-managed). Bare `python` is the Microsoft Store stub. Always use `$WHISPERX_PY`.
- GPU: NVIDIA RTX 4060 Ti (8 GB). WhisperX runs on CUDA float16. Fall back to CPU int8 if CUDA errors.
- WhisperX venv `~/.cache/video-editor/whisperx-venv` (torch 2.8.0+cu128, torchaudio 2.8.0, `hf_xet`; a torchcodec warning at import is harmless). Create it once and never recreate or `--clear` it. PyPI torch is CPU-only on Windows: reinstall the SAME torch/torchaudio versions from `https://download.pytorch.org/whl/cu128` with `--reinstall-package`. Never upgrade torch past WhisperX's pin.
- ClearerVoice venv `~/.cache/video-editor/clearvoice-venv` (`$CLEARVOICE_PY`; torch 2.8.0+cu128 trio first, then `clearvoice==0.1.2`), kept apart from WhisperX. Checkpoints in `~/.cache/video-editor/clearvoice-models/checkpoints`.
- Models cached in `$HF_HOME`: faster-whisper large-v3, and the Portuguese aligner `jonatasgrosman/wav2vec2-large-xlsr-53-portuguese`. With cached models, run with `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`, or transformers tries to fetch an unneeded `model.safetensors`.
- The internet here is slow (about 0.7 MB/s), and multi-GB downloads stall. Use `scripts/fetch_align_model.py <lang>` (resume plus retries) for a new language.

## Workflow
**Raw footage plus "edit this video" means the whole pipeline**: use the **`edit-video` skill**. It runs the skills below in this order, keeps a resumable ledger (`scripts/pipeline.py`, `out/<stem>/<stem>.pipeline.json`), and stops only at the cut approval (unless I said straight to the timeline) and the review before export. Any single step can also be asked for on its own.

1. **`rough-cut`**: copy in, transcribe (`transcribe.py`, once per clip), propose the cut (`propose_cuts.py`), build in Resolve, verify frame for frame (the proof gate).
2. **`color-grade`**: the look LUT built from code (`color_grade.py`, `color_presets.json`) on the Post-Clip node of one color group. Camera footage only: screen recordings and the `raw` TikTok format skip it.
3. **`graphics-captions`**: read the live timeline back, storyboard, build captions + callouts with HyperFrames (`graphics.py`, `graphics-styles/`), render a transparent ProRes 4444 overlay onto V2 `Graphics`, then the QA gate (`pipeline.py gate <stem> graphics` + frames from Resolve).
4. **`audio-enhance`** (opt-in, offered with the cut): ClearerVoice removes buzz, rumble and room echo (`audio_enhance.py`); ReplaceClip swaps the clean audio in.
5. **`audio-polish`**: measured clip gain into the A1 limiter (`audio_polish.py`, `audio_presets.json`), verified on a render.
6. **`sound-design`**: code-built SFX cued to the graphics events (`sound_design.py`, `sfx_presets.json`) on `SFX` tracks.
7. **`background-music`**: a free-licensed track found and checked on YouTube, cut and leveled under the voice (`music_bed.py`, `music_presets.json`) on a `Music` track.
8. **Review**: I watch the timeline and say go (or trim, or give notes; see "How my taste changes").
9. **`export-video`**: Resolve renders one ProRes master; `export.py` encodes, verifies and copies the platform files to Downloads (`export_presets.json`), then the final gate.

Outside the pipeline: **`beat-sync`** for music-driven edits (image sequences, drops). `beat_grid.py` measures the music's tick grid, marks every tick on the timeline, then moves the cuts onto the ticks with SetStart/SetEnd, so transitions stay. Beats come from onset detection, never WhisperX (it only hears speech).

## How my taste changes
- My taste lives in the "My ... taste" sections below and in the presets. The skills follow it; they never change it on their own.
- When I trim a cut by hand or give notes ("captions too big", "music too loud"), Claude measures or restates what changed, proposes it as a **general rule** (which preset, style or rule, old → new value) and asks me before changing the default. A one-off fix for one video stays in that video's timeline and changes nothing.
- Once I agree: update the preset / style / script default and the matching taste section here, drop its "provisional" note if this settles it, and offer to commit. Never notes about one clip.
- Items marked provisional get raised at the review of the first real video.

## My export taste
- Export only when I say go. Long: 3840x2160 at 50 Mbps (80 at 48-60 fps), upscaled from a 1080 timeline. Vertical: 1080x1920 at 14 Mbps (22 at 48-60 fps) for Reels, TikTok and Shorts; `--4k` adds 2160x3840 at 45 Mbps (68) for Shorts.
- H.264 High, 2-pass VBR capped at 1.5x (YouTube asks for VBR, not CBR), closed GOP, BT.709 tags with tv range, MP4 faststart; AAC-LC 384k 48 kHz (YouTube's stereo figure). Never change the frame rate or the audio level.
- Resolve renders the master (its Quick Export can't set size or bitrate); ffmpeg makes every deliverable. Never crop or pad to change shape silently.
- An ad cut (`--ad`) mutes the `Music` track: the free music licences don't cover ads.
- Set 2026-12-13 from my numbers, adjusted to the platform specs. Review on the first real upload.

## My sound taste
- Sound effects follow the graphics: a whoosh + pop when a name tag lands, whoosh + riser + ding when a stat card counts up, a short whoosh as a callout leaves, a soft tick on each caption group (preset `reels`; `minimal` = callouts only).
- Effects are built from code (`sound_design.py`), never downloaded; new sounds are new functions, new mappings are new presets.
- Levels are relative to the voice target and stay well under it (bed peaks ~10 dB below the voice). The voice track and its limiter are never touched.
- Provisional (set on a test take, 2026-12-13). Review it with me on the first real video.

## My music taste
- Background music: a free-licensed track that fits its vibe (for nature explainers, uplifting acoustic / cinematic), on an audio track named `Music`.
- **15 LU under the voice** (-32 LUFS against the -17 voice, preset `reels`), measured on every video. Use the section that builds through the video, 0.3 s fade-in, 2.5 s fade-out landing where the track itself drops.
- Read the licence, never trust "no copyright" in a title. Never CC BY-ND or unclear claims. Save the credit lines in `out/music/` and give them to me for the description; the free licences don't cover sponsored or brand videos.
- Approved by ear on the test take (2026-12-13, "Geography" by Aylex).

## My graphics taste
- One style per purpose in `graphics-styles/`; new looks become new style folders, not one-off edits.
- Default (`reels`): word-synced captions, 2-3 words per group, Montserrat 900 uppercase, the spoken word on an amber pill; name tags the first time a subject appears and a count-up stat card for numbers I say. Never invent facts for a card.
- Graphics are one transparent overlay on the `Graphics` track, rebuilt from the live timeline; the color look never grades it.
- Provisional (set on a test take, 2026-12-13). Review it with me on the first real video.

## My color taste
- Default look: **Autumn-Rec709 at 80 % intensity, 120 % saturation** (preset `autumn`), on the Post-Clip node of a color group (`v-ops look`) that every clip joins. Clip grades stay free for per-shot fixes.
- Looks are code in `color_grade.py` (no downloaded LUTs); intensity and saturation are baked into the preset's LUT, since the API can't set node gain or saturation. Tune the presets or the look function, never hand-edit a .cube.
- Outside LUTs (3D .cube) come in with `color_grade.py import` as presets of their own, with the same intensity / saturation knobs. The .cube itself is never committed. Check which input it expects (Rec.709 vs camera log) before using it on iPhone footage.
- The look is provisional (set on a test take, 2026-12-13). Review it with me on the first real video.

## My audio taste
- Amplify, then a hard limiter: the voice should sound clear, crisp and saturated. Default (`reels`): kept speech at **-17 LUFS into a -6 dBFS limiter**.
- The gain is measured on every video, never a fixed number. Mono must land exactly like stereo.
- Clean before polishing: buzz, rumble and room echo come out first (ClearerVoice), then gain and limiter. The voice's level and tone must not change.
- Explainers: a second voice through a phone or speaker gets lifted when it sits more than 3 dB under my voice.
- Pick the preset by the video's purpose (`reels`, `explainer`, `long-form`). Tune the presets, not one-off numbers.
- These audio numbers are provisional (set on a test take, 2026-12-13). Review them with me on the first real video, likely on another mic.

## My editing taste (learned from my own trims; keep refining)
- **Tight jump cuts.** Cut every pause of 0.35 s or more, between sentences AND inside them. Keep every piece as its own clip, never flattened, so I can trim each edit point.
- **Heads:** start about 2 frames (0.07 s) before the first word's sound. **Always cut the inhale before a phrase.**
- **Tails:** end about 3–5 frames (0.10–0.15 s) after the last sound fades. No lingering room tone or breaths.
- **Retakes:** keep the last complete, clean take. Drop false starts, restarts and off-script chatter (e.g. "só pra testar" before I begin).
- Keep my voice and personality. Don't reorder or rewrite what I say.
- When I adjust a cut by hand, read my timeline back, measure the difference against the proposal, and fold the pattern into these rules and the `propose_cuts.py` defaults.

## My footage
- Usually iPhone, vertical 720x1280, 30 fps (slightly VFR), AAC. I narrate in Portuguese (`--lang pt`), with long pauses, sometimes inside sentences.

## Editor app
- **DaVinci Resolve Studio 21.2.1.7** (Windows), driven live through Blackmagic's built-in connector.
- Connector: `.mcp.json` runs `C:\Program Files\Blackmagic Design\DaVinci Resolve\ResolveMCP.exe` directly as a stdio server (server name `davinci-resolve`). `ResolveMCP.exe --test` checks the handshake from a shell.
- Tools: `run_script` (sandboxed: no file, OS or network access, so paste frame lists in as literals), `run_script_unsafe`, `get_image`/`get_thumbnails`, `search_scripting_api`/`get_scripting_api`, `get_docs`, `launch_resolve`. Call `get_whats_new` before using unfamiliar APIs. `describe_timeline` is broken in 21.2.1.7 ("name 'tracing' is not defined"); read timelines with `GetItemListInTrack`.
- Test project: **`v-ops`**. It's fine to use for tests and rough cuts. Its timeline rate can only change while it has no timelines, so footage at a different rate needs another new, named project.
- Never touch a project that holds other work, e.g. `Jelb_reels`, unless I name it and ask to adopt it (edit-video "Adopt a project already started"): then work only on a duplicate of my timeline. Never save an "Untitled Project" (`launch_resolve` opens on it, so load `v-ops` first).
- Build with CreateEmptyTimeline plus ONE AppendToTimeline call (startFrame/endFrame, end exclusive, no recordFrame). Never use CreateTimelineFromClips.
- The API can add Fairlight FX (`AddEffect('audio', ...)`) and set clip `AudioVolume`, but cannot set any FX or mixer parameter. Limiters come from saved Fairlight Configuration presets (`ApplyFairlightPresetToCurrentTimeline`, verified to carry A1 Dynamics; `v-ops reels` = limiter at -6). `AnalyzeAudioLevels` includes clip volume but ignores FX.
- LUTs: Resolve reads `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT` (writable without admin); ours go in its `v-ops\` folder. Call `project.RefreshLUTList()` before `SetLUT` on a new file. The `v-ops` project is non-color-managed DaVinci YRGB, Rec.709 Gamma 2.4, so a node's LUT sees plain Rec.709 video.
- Render through Quick Export (not on the Media page); `AddRenderJob`/`StartRendering` fails from scripting.
- Prefer the API. Use computer use in Resolve only when I ask, never on the timeline (a click bladed a clip once), and never type unless a field is in edit mode: stray keys go to the timeline.
- The Fairlight track limiter has no lookahead: transients overshoot its threshold by a few dB for under 5 ms.

## Working style
- Just do it. Don't ask permission for folders, scripts or commands. Be concise.
- Ask me only for: the editor choice, installer popups, clicks in the editing app, approving the cut list (unless I said to put it straight on the timeline), the go to export, and changes to my taste defaults.
- If something fails twice, stop and tell me.
- Record non-obvious facts about my setup or taste in this file, as general rules.
