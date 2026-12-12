# v-ops: AI video editor

I film raw talking-head footage. Claude is the editor: it transcribes the footage, proposes a cut, and once I approve, puts the cut on my editing app's timeline. Keep it simple: connect to the app, cut one video, get it onto the timeline.

## Layout
- `raw/`: raw clips. Copy them in, never move them. Never commit them (gitignored).
- `transcript/`: `words.json` (WhisperX words) and `cuts.json` (approved cut list).
- `scripts/`: every script sources `scripts/env.sh` first.
- `vendor/`: cloned connectors (gitignored).
- `out/`: renders, logs, temp WAVs (gitignored).

## Environment (Windows 11, Git Bash, never WSL, no Docker)
- Decided 2026-12-11: everything runs natively, without Docker. Editor connectors (Premiere's CEP bridge folder, Resolve's built-in connector) must reach the host app, and bind mounts break file watching and slow down ffmpeg I/O. uv venvs provide the isolation.
- `scripts/env.sh` is the single source of truth: it sets PATH for ffmpeg and node (winget installs don't reach the shell PATH), `PYTHONUTF8=1`, `HF_HUB_DISABLE_SYMLINKS=1`, `HF_HOME`, and `WHISPERX_PY`.
- Tools: ffmpeg/ffprobe 9.1 (gyan full build, has libx264, h264_nvenc, aac), Node v26.15.0, uv 0.10.0, git 2.53, Python 3.11.14 (uv-managed).
- GPU: NVIDIA RTX 4060 Ti (8 GB), driver 616.92. WhisperX runs on CUDA float16. Fall back to CPU int8 if CUDA errors.
- WhisperX venv (verified 2026-12-11: torch 2.8.0+cu128, torchaudio 2.8.0, CUDA OK on the 4060 Ti, `whisperx.asr` imports; a torchcodec warning at import is harmless because WhisperX falls back to ffmpeg): `~/.cache/video-editor/whisperx-venv` (python at `Scripts/python.exe`). Create it once and never recreate or `--clear` it. PyPI torch is CPU-only on Windows: reinstall the SAME torch/torchaudio versions from `https://download.pytorch.org/whl/cu128` with `--reinstall-package`. Never upgrade torch past WhisperX's pin, because torchvision breaks.

## Workflow
1. Transcribe: ffmpeg to a 16 kHz mono WAV, then WhisperX large-v3 with word alignment, saved to `transcript/words.json`. Never transcribe the same footage twice.
2. Cut: write `transcript/cuts.json` as `{"segments":[{"start","end","text"}]}` in raw-clip seconds. Cut filler, dead air, false starts and restarts. Keep the best complete take (usually the last). Keep my voice and personality. Pad 0.08 s before and 0.12 s after each piece, never reach into a cut word, and split the gap when two pieces are closer than that, so pieces never overlap. **Show me the list and wait for my approval.**
3. Build: ffprobe the raw for frame rate, size and orientation. The timeline matches the footage. Snap every cut point to whole frames. Afterwards verify clip count, each clip's length and the total, frame for frame, against `cuts.json`. Never flatten the cut into one clip: every cut is a real edit point I can trim.

## Editor app
- **DaVinci Resolve Studio 21.2.1.7** (Windows). Driven live through Blackmagic's built-in connector.
- Connector: `.mcp.json` runs `C:\Program Files\Blackmagic Design\DaVinci Resolve\ResolveMCP.exe` directly as a stdio server (server name `davinci-resolve`). This skips File > Setup AI Assistants. The `DaVinciResolve.mcpb` bundle next to it is only a Node wrapper that spawns the same exe. `ResolveMCP.exe --test` checks the handshake from a shell.
- Tools: `run_script` (sandboxed: no file, OS or network access, so paste frame lists in as literals), `run_script_unsafe` (full OS access, only when needed), `describe_timeline`, `get_image`/`get_thumbnails`, `search_scripting_api`/`get_scripting_api`, `get_docs` (SKILLS.md has recipes: create a project, import media, append clips, transcript cuts). Call `get_whats_new` before using unfamiliar APIs.
- Working project: **`v-ops`** (created and saved by script on 2026-12-12; the round-trip test of adding a marker and reading it back passed). New projects default to 1920x1080 at 24 fps, so set the timeline rate and resolution from ffprobe before importing footage.
- Work only in a NEW, empty, saved, named project. Never touch a project that holds other work, e.g. `Jelb_reels`. Never save an "Untitled Project", because it hangs on a name dialog.
- Build with CreateEmptyTimeline plus ONE AppendToTimeline call (clip infos with startFrame/endFrame, end exclusive, no recordFrame). Never use CreateTimelineFromClips: with one source file it lays only the first piece. Set `timelineFrameRate` from ffprobe before building. A script can't set the playback frame rate, so I set it by hand.

## Working style
- Just do it. Don't ask permission for folders, scripts or commands. Be concise.
- Ask me only for: the editor choice, installer popups, clicks in the editing app, and approving the cut list.
- If something fails twice, stop and tell me.
- Record non-obvious facts about my footage or setup in this file.
