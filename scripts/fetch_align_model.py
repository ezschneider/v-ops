"""Download (resume) a WhisperX alignment model with retries.

Slow or flaky connections stall big HF downloads. This loads the aligner the same
way WhisperX does, over plain HTTP (resumes .incomplete blobs), retrying on errors.
Usage: "$WHISPERX_PY" scripts/fetch_align_model.py pt [tries]
"""
import os
import sys
import time

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")      # plain HTTP resumes partial blobs
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")  # a stalled socket raises instead of hanging

import whisperx  # noqa: E402

lang = sys.argv[1] if len(sys.argv) > 1 else "pt"
tries = int(sys.argv[2]) if len(sys.argv) > 2 else 20
for n in range(1, tries + 1):
    try:
        whisperx.load_align_model(language_code=lang, device="cpu")
        print(f"aligner for '{lang}' ready (attempt {n})")
        break
    except Exception as e:
        print(f"attempt {n} failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
        time.sleep(5)
else:
    sys.exit("gave up")
