"""WhisperX large-v3 transcription with word-level alignment.

Usage (from Git Bash, after `source scripts/env.sh`):
    "$WHISPERX_PY" scripts/transcribe.py raw/CLIP.mp4 [transcript/CLIP.words.json] [--lang pt]
"""
import json
import subprocess
import sys
from pathlib import Path


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    lang = None
    if "--lang" in sys.argv:
        lang = sys.argv[sys.argv.index("--lang") + 1]
        args = [a for a in args if a != lang]
    src = Path(args[0])
    out = Path(args[1]) if len(args) > 1 else Path("transcript") / (src.stem + ".words.json")
    if out.exists():
        sys.exit(f"{out} already exists; never transcribe the same footage twice.")

    from paths import vfile
    wav = vfile(src.stem, "_16k.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ac", "1",
                    "-ar", "16000", "-vn", str(wav)], check=True)

    import torch
    import whisperx

    device = "cuda" if torch.cuda.is_available() else "cpu"
    compute = "float16" if device == "cuda" else "int8"
    try:
        model = whisperx.load_model("large-v3", device, compute_type=compute, language=lang)
    except Exception as e:  # CUDA trouble -> CPU int8
        print("CUDA load failed, falling back to CPU int8:", e)
        device, compute = "cpu", "int8"
        model = whisperx.load_model("large-v3", device, compute_type=compute, language=lang)

    audio = whisperx.load_audio(str(wav))
    result = model.transcribe(audio, batch_size=8 if device == "cuda" else 4)
    language = result["language"]
    print("language:", language, "| device:", device, compute)

    align_model, meta = whisperx.load_align_model(language_code=language, device=device)
    aligned = whisperx.align(result["segments"], align_model, meta, audio, device,
                             return_char_alignments=False)

    words = []
    for seg in aligned["segments"]:
        for w in seg.get("words", []):
            words.append({k: w.get(k) for k in ("word", "start", "end", "score")})
    payload = {
        "source": src.as_posix(),
        "language": language,
        "model": "large-v3",
        "segments": [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}
                     for s in aligned["segments"]],
        "words": words,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}: {len(payload['segments'])} segments, {len(words)} words")


if __name__ == "__main__":
    main()
