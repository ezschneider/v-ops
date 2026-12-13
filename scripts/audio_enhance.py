"""Audio enhance: clean background noise (buzz, rumble, fan/AC) and room echo from a raw clip's
speech with ClearerVoice-Studio, then put the cleaned audio back on the clip's own video.

Runs BEFORE audio polish: denoise the raw signal first, then measure loudness on the clean speech,
so gain and the limiter never pump the noise up.

    raw clip --ffmpeg--> 48 kHz mono wav --MossFormer2_SE_48K--> cleaned wav (optional dry mix)
             --ffmpeg--> out/<stem>.enhanced.mov  (original video stream copied, PCM audio, same timing)
In Resolve the media pool clip is pointed at that .mov with ReplaceClip, so every cut, trim and
clip volume on the timeline stays as it is (see the audio-enhance skill).

Usage (Git Bash, after `source scripts/env.sh`):
    "$CLEARVOICE_PY" scripts/audio_enhance.py raw/CLIP.mp4 [--model MossFormer2_SE_48K] [--dry 0.0]
    "$CLEARVOICE_PY" scripts/audio_enhance.py --report raw/CLIP.mp4 out/CLIP.enhanced.mov [--spans out/CLIP.spans.json]
--dry mixes some original back in (0.0 = fully cleaned, 0.15 = 15 % original) if the result sounds too processed.
--report measures noise floor, low-frequency rumble and hum peaks in the pauses, plus speech level, before vs after.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from paths import free, video_dir

import numpy as np

SR = 48000
MODELS_DIR = Path.home() / ".cache" / "video-editor" / "clearvoice-models"   # checkpoints land in ./checkpoints here


def load(path, sr=SR):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def write_wav(path, a, sr=SR):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                    "-c:a", "pcm_f32le", str(path)], input=np.ascontiguousarray(a, np.float32).tobytes(), check=True)


def enhance(src, model, dry, out_dir):
    src = Path(src).resolve()
    stem = src.stem
    out_dir = Path(out_dir).resolve() if out_dir else video_dir(stem)
    dry_a = load(src)
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / f"{stem}.wav"
        write_wav(inp, dry_a)
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        os.chdir(MODELS_DIR)                       # clearvoice resolves checkpoints/<model> from the cwd
        from clearvoice import ClearVoice
        cv = ClearVoice(task="speech_enhancement", model_names=[model])
        wet = cv(input_path=str(inp), online_write=False)
        wet = np.asarray(wet, dtype=np.float32).reshape(-1)
    # Same length as the source, sample for sample, so every timeline frame lines up.
    wet = np.pad(wet, (0, max(0, len(dry_a) - len(wet))))[: len(dry_a)]
    mix = (1 - dry) * wet + dry * dry_a
    wav = free(out_dir / f"{stem}.enhanced.wav")  # -v2 when Resolve holds the old one
    write_wav(wav, mix)
    mov = free(out_dir / f"{stem}.enhanced.mov")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "pcm_s24le", "-ar", str(SR), "-ac", "2",   # dual-mono, like the original stereo
                    "-map_metadata", "0", "-movflags", "+faststart", str(mov)], check=True)
    meta = {"source": str(src), "model": model, "dry": dry, "wav": str(wav), "mov": str(mov),
            "samples_in": int(len(dry_a)), "samples_model": int(len(wet))}
    (out_dir / f"{mov.stem}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps(meta, indent=1))


def report(before, after, spans_file=None):
    from scipy.signal import welch
    a, b = load(before), load(after)
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    w = 2400                                   # 50 ms windows
    k = n // w
    ra = 20 * np.log10(np.sqrt((a[: k * w].reshape(k, w) ** 2).mean(1)) + 1e-9)
    speechish = ra > np.percentile(ra, 60)
    if spans_file:                             # quiet = outside the kept pieces (the cut pauses)
        d = json.loads(Path(spans_file).read_text(encoding="utf-8"))
        keep = np.zeros(n, bool)
        for s, e in d["spans"]:
            keep[int(s / d["fps"] * SR): int(e / d["fps"] * SR)] = True
        kw = keep[: k * w].reshape(k, w)
        speechish = kw.all(1)
        outside = ~kw.any(1)
        quiet = outside & (ra < np.percentile(ra[outside], 40))
    else:
        quiet = ra < np.percentile(ra, 15)

    def stats(x):
        fr = x[: k * w].reshape(k, w)
        r = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-9)
        q = fr[quiet].ravel()
        f, p = welch(q, SR, nperseg=SR, noverlap=SR // 2)
        db = 10 * np.log10(p + 1e-20)

        def band(lo, hi):
            return round(float(10 * np.log10(p[lo:hi].sum() + 1e-20)), 1)

        def peak(h):
            nb = np.r_[db[h - 12: h - 4], db[h + 5: h + 13]]
            return round(float(db[h - 1: h + 2].max() - np.median(nb)), 1)

        return {"noise_floor_db": round(float(np.median(r[quiet])), 1),
                "speech_db": round(float(np.median(r[speechish])), 1),
                "rumble_20_300hz_db": band(20, 300), "mid_300_4k_db": band(300, 4000), "hiss_4k_12k_db": band(4000, 12000),
                "hum_peaks_db": {h: peak(h) for h in (50, 60, 100, 120, 180, 200, 240)}}

    sa, sb = stats(a), stats(b)
    sa["snr_db"] = round(sa["speech_db"] - sa["noise_floor_db"], 1)
    sb["snr_db"] = round(sb["speech_db"] - sb["noise_floor_db"], 1)
    print(json.dumps({"before": sa, "after": sb}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("after", nargs="?")
    ap.add_argument("--model", default="MossFormer2_SE_48K")
    ap.add_argument("--dry", type=float, default=0.0)
    ap.add_argument("--out", help="folder (default out/<stem>/)")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--spans")
    a = ap.parse_args()
    if a.report:
        report(a.src, a.after, a.spans)
    else:
        enhance(a.src, a.model, a.dry, a.out)


if __name__ == "__main__":
    sys.exit(main())
