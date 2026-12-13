# v-ops: AI video editor

I film raw talking-head footage. Claude is the editor: it transcribes the footage, proposes a cut, and puts the cut on my editing app's timeline. Keep it simple: connect to the app, cut one video, get it onto the timeline.

## What goes in git
Only the agent setup: `CLAUDE.md`, `.claude/` (skills), `.mcp.json`, `scripts/`, `graphics-styles/`, and the ignore files. The repo stays clip-agnostic. Never commit raw media, transcripts, cut lists, renders, logs, or anything named after a specific clip. `raw/`, `transcript/` and `out/` are gitignored except for their `.gitkeep`. My editing taste belongs in this file and the skills, written as general rules, not as notes about one clip.

## Layout
- `raw/`: raw clips. Copy them in, never move them.
- `transcript/`: per clip, `<stem>.words.json` (WhisperX words) and `<stem>.cuts.json` (cut list).
- `scripts/`: every script sources `scripts/env.sh` first.
- `vendor/`: cloned connectors.
- `out/`: 16 kHz WAVs, logs, renders.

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
**Raw footage plus "edit this video" means the whole pipeline**: use the **`edit-video` skill** (`.claude/skills/edit-video/SKILL.md`). It runs every skill below in order, with a proof gate after the cut and a QA gate after the graphics, and keeps a resumable ledger (`scripts/pipeline.py`, `out/<stem>.pipeline.json`). It stops only at the cut approval (unless I said straight to the timeline) and the final review before export. Order: intake → cut → grade (camera only; screen recordings and the `raw` TikTok format skip it) → graphics → voice cleanup (opt-in) → levels → SFX → music → review → export.

The steps one by one: use the **`rough-cut` skill** (`.claude/skills/rough-cut/SKILL.md`): transcribe, propose the cut, build in Resolve, verify frame for frame. Scripts: `transcribe.py`, `propose_cuts.py`, `fetch_align_model.py`.
Then the **`audio-enhance` skill** (`.claude/skills/audio-enhance/SKILL.md`): clean buzz, rumble and room echo with ClearerVoice (MossFormer2_SE_48K) and swap the cleaned audio in with ReplaceClip. Script `audio_enhance.py`.
Then the **`audio-polish` skill** (`.claude/skills/audio-polish/SKILL.md`): measure the kept speech, bake clip gain, put on the A1 limiter, verify on a render. Script `audio_polish.py`, presets in `scripts/audio_presets.json`.
Then the **`color-grade` skill** (`.claude/skills/color-grade/SKILL.md`): build the look LUT from code, put every clip in one color group, set the LUT on its Post-Clip node, verify against the LUT math. Script `color_grade.py`, presets in `scripts/color_presets.json`.
Then the **`graphics-captions` skill** (`.claude/skills/graphics-captions/SKILL.md`): read the live timeline back, build captions + callouts as a HyperFrames project, render a transparent ProRes 4444 .mov and lay it on a V2 track named `Graphics`. Script `graphics.py`; looks are styles in `graphics-styles/` (one folder per style, shared templates in `_base/`).

Then the **`sound-design` skill** (`.claude/skills/sound-design/SKILL.md`): synthesize the SFX pack from code, cue it to the graphics events (`out/graphics/<stem>/events.json`), lay each effect as its own clip on `SFX 1`/`SFX 2` audio tracks, verify level and sync on a render. Script `sound_design.py`, presets in `scripts/sfx_presets.json`.
Then the **`background-music` skill** (`.claude/skills/background-music/SKILL.md`): find a free-licensed track on YouTube that fits, download it with yt-dlp, cut the section that builds through the video, fade it, and set it a measured level under the voice on a `Music` track, verified on a render. Script `music_bed.py`, presets in `scripts/music_presets.json`.
Then the **`export-video` skill** (`.claude/skills/export-video/SKILL.md`): when I say go, Resolve Quick-Exports one ProRes 422 HQ master and `export.py` encodes the platform files from it, verifies them, names them and copies them to Downloads. Presets in `scripts/export_presets.json`.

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
- Never touch a project that holds other work, e.g. `Jelb_reels`. Never save an "Untitled Project" (`launch_resolve` opens on it, so load `v-ops` first).
- Build with CreateEmptyTimeline plus ONE AppendToTimeline call (startFrame/endFrame, end exclusive, no recordFrame). Never use CreateTimelineFromClips.
- The API can add Fairlight FX (`AddEffect('audio', ...)`) and set clip `AudioVolume`, but cannot set any FX or mixer parameter. Limiters come from saved Fairlight Configuration presets (`ApplyFairlightPresetToCurrentTimeline`, verified to carry A1 Dynamics; `v-ops reels` = limiter at -6). `AnalyzeAudioLevels` includes clip volume but ignores FX.
- LUTs: Resolve reads `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT` (writable without admin); ours go in its `v-ops\` folder. Call `project.RefreshLUTList()` before `SetLUT` on a new file. The `v-ops` project is non-color-managed DaVinci YRGB, Rec.709 Gamma 2.4, so a node's LUT sees plain Rec.709 video.
- Render through Quick Export (not on the Media page); `AddRenderJob`/`StartRendering` fails from scripting.
- Prefer the API. Use computer use in Resolve only when I ask, never on the timeline (a click bladed a clip once), and never type unless a field is in edit mode: stray keys go to the timeline.
- The Fairlight track limiter has no lookahead: transients overshoot its threshold by a few dB for under 5 ms.

## Working style
- Just do it. Don't ask permission for folders, scripts or commands. Be concise.
- Ask me only for: the editor choice, installer popups, clicks in the editing app, and approving the cut list (unless I said to put it straight on the timeline).
- If something fails twice, stop and tell me.
- Record non-obvious facts about my setup or taste in this file, as general rules.
