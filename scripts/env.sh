# Source this from every script: . "$(dirname "$0")/env.sh"
# Single source of truth for tool paths and env vars (Windows / Git Bash).
export PYTHONUTF8=1
export HF_HUB_DISABLE_SYMLINKS=1
export PYTHONIOENCODING=utf-8

FFMPEG_BIN="/c/Users/quiel/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.1-full_build/bin"
NODE_BIN="/c/Program Files/nodejs"
export PATH="$FFMPEG_BIN:$NODE_BIN:$PATH"

export VE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export WHISPERX_VENV="$HOME/.cache/video-editor/whisperx-venv"
export WHISPERX_PY="$WHISPERX_VENV/Scripts/python.exe"
export HF_HOME="$HOME/.cache/video-editor/hf"
export CLEARVOICE_VENV="$HOME/.cache/video-editor/clearvoice-venv"
export CLEARVOICE_PY="$CLEARVOICE_VENV/Scripts/python.exe"
# HyperFrames CLI launcher (skills installed globally with `npx skills add heygen-com/hyperframes --all -g -a claude-code`)
export HYPERFRAMES_CLI="$HOME/.claude/skills/hyperframes/scripts/plugin-cli.mjs"
