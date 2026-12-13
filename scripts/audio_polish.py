"""Audio polish: measure the kept speech of a cut and solve the clip gain that lands it on a
preset's loudness target after a hard limiter. Measured every time, never a fixed number.

Pipeline it models (what Resolve does after the gains are set):
    source -> clip volume (gain + per-piece lift) -> A1 track limiter (ceiling) -> mix
The limiter is simulated with ffmpeg alimiter (lookahead, no auto-level), so the gain accounts
for the loudness the limiter shaves off. Loudness is BS.1770 integrated with true peak (ebur128).
Mono sources are measured as dual-mono, which is how Resolve plays mono on a stereo track,
so a mono clip lands exactly like a stereo one.

Usage (Git Bash, after `source scripts/env.sh`):
    "$WHISPERX_PY" scripts/audio_polish.py out/<stem>/<stem>.spans.json [--preset reels] [--target -17] [--ceiling -6]
    "$WHISPERX_PY" scripts/audio_polish.py --verify out/<stem>/<render>.wav [--preset reels]
The spans file is dumped from Resolve (see the audio-polish skill): {"source", "fps", "spans": [[s,e),...]}.
Writes <spans>.polish.json and prints VOLUMES, the per-item clip volume in dB, in timeline order.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np

SR = 48000
PRESETS = Path(__file__).with_name("audio_presets.json")
MIN_PIECE_S = 0.5      # pieces shorter than this are too short to measure on their own


def load_preset(name, target=None, ceiling=None):
    cfg = json.loads(PRESETS.read_text(encoding="utf-8"))
    p = dict(cfg["presets"][name or cfg["default"]])
    p["name"] = name or cfg["default"]
    p["resolve_offset_db"] = cfg.get("resolve_limiter_offset_db", 0.0)
    if target is not None:
        p["target_lufs"] = target
    if ceiling is not None:
        p["ceiling_db"] = ceiling
    return p


def channels(src):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                          "stream=channels", "-of", "csv=p=0", src], capture_output=True, text=True)
    return int(out.stdout.strip())


def decode(src):
    """Whole audio as float32 (n, 2). Mono is duplicated to both sides (dual-mono)."""
    ch = channels(src)
    take = 1 if ch == 1 else 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-map", "0:a:0", "-ac", str(take),
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.float32).reshape(-1, take)
    if take == 1:
        a = np.repeat(a, 2, axis=1)
    return a, ch


def measure(a, gain_db=0.0, ceiling_db=None):
    """(integrated LUFS, true peak dBTP) of stereo float32 audio after gain and optional limiter."""
    chain = [f"volume={gain_db:.3f}dB"]
    if ceiling_db is not None:
        chain.append(f"alimiter=limit={10 ** (ceiling_db / 20):.5f}:attack=5:release=50:level=0:latency=1")
    chain.append("ebur128=peak=true:framelog=quiet")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(SR), "-ac", "2",
                        "-i", "-", "-af", ",".join(chain), "-f", "null", "-"],
                       input=np.ascontiguousarray(a, dtype=np.float32).tobytes(), capture_output=True)
    err = r.stderr.decode("utf-8", "replace")
    summary = err[err.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary).group(1).replace("-inf", "-70"))
    tp = float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1).replace("-inf", "-70"))
    return i, tp


def polish(spans_file, preset):
    d = json.loads(Path(spans_file).read_text(encoding="utf-8"))
    audio, ch = decode(d["source"])
    fps = d["fps"]
    pieces = [audio[int(round(s / fps * SR)): int(round(e / fps * SR))] for s, e in d["spans"]]

    # Per-piece loudness (only pieces long enough for a gated measurement).
    loud = []
    for p in pieces:
        loud.append(measure(p)[0] if len(p) >= MIN_PIECE_S * SR else None)
    valid = [(l, len(p)) for l, p in zip(loud, pieces) if l is not None and l > -60]
    # Main voice = duration-weighted median piece loudness (robust to a second, quieter voice).
    order = sorted(valid)
    half, acc, main = sum(n for _, n in order) / 2, 0, order[-1][0]
    for l, n in order:
        acc += n
        if acc >= half:
            main = l
            break

    lifts = [0.0] * len(pieces)
    if preset.get("lift_below_db") is not None:
        for k, l in enumerate(loud):
            if l is not None and l > -60 and main - l > preset["lift_below_db"]:
                lifts[k] = round(min(main - l, preset["max_lift_db"]), 2)

    lifted = np.concatenate([p * 10 ** (g / 20) for p, g in zip(pieces, lifts)])
    raw_i, raw_tp = measure(lifted)
    target, ceiling = preset["target_lufs"], preset["ceiling_db"]
    gain = target - raw_i
    for _ in range(8):  # the limiter eats loudness: iterate until post-limiter loudness hits target
        out_i, out_tp = measure(lifted, gain, ceiling)
        if abs(out_i - target) < 0.05:
            break
        gain += target - out_i
    if gain > 30 - max(lifts):
        raise SystemExit(f"needs {gain:.1f} dB, beyond Resolve's +30 dB clip volume: the source is too quiet")

    # Resolve's track limiter shaves less loudness than alimiter: calibrated offset, then verify on a render.
    volumes = [round(gain + l - preset["resolve_offset_db"], 2) for l in lifts]
    res = {"preset": preset, "source": d["source"], "source_channels": ch, "pieces": len(pieces),
           "main_voice_lufs": round(main, 2), "piece_lufs": [None if l is None else round(l, 2) for l in loud],
           "lifts_db": lifts, "kept_speech_lufs": round(raw_i, 2), "kept_speech_tp": round(raw_tp, 2),
           "gain_db": round(gain, 2), "predicted_lufs": round(out_i, 2), "predicted_tp": round(out_tp, 2),
           "limiter_gr_db": round(raw_i + gain - out_i, 2), "volumes_db": volumes}
    sp = Path(spans_file)
    out = sp.with_name(sp.name.removesuffix(".spans.json").removesuffix(".json") + ".polish.json")
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"source {Path(d['source']).name}: {ch} ch{' (measured as dual-mono)' if ch == 1 else ''}, {len(pieces)} pieces")
    print(f"kept speech {raw_i:.2f} LUFS / {raw_tp:.2f} dBTP; main voice {main:.2f} LUFS")
    if any(lifts):
        print("lifted pieces: " + ", ".join(f"#{k + 1} +{g} dB" for k, g in enumerate(lifts) if g))
    print(f"gain {gain:+.2f} dB -> {out_i:.2f} LUFS, {out_tp:.2f} dBTP after a {ceiling} dBFS limiter "
          f"({raw_i + gain - out_i:.2f} dB eaten by the limiter)")
    if preset["resolve_offset_db"]:
        print(f"Resolve limiter offset -{preset['resolve_offset_db']} dB applied to VOLUMES (calibrated on renders)")
    print(f"wrote {out}")
    print("VOLUMES = " + json.dumps(volumes))


def verify(path, preset):
    a, ch = decode(path)
    i, tp = measure(a)
    ok_i = abs(i - preset["target_lufs"]) <= 0.5
    ok_tp = tp <= preset["ceiling_db"] + 0.5   # true peak can overshoot a sample-peak limiter slightly
    # Overshoot events above the ceiling: Resolve's track limiter has no lookahead, so fast
    # transients slip through for a fraction of a millisecond. Report how long they last.
    over = np.flatnonzero(np.abs(a).max(axis=1) > 10 ** (preset["ceiling_db"] / 20))
    events = np.split(over, np.flatnonzero(np.diff(over) > SR // 1000) + 1) if len(over) else []
    lens_ms = [(e[-1] - e[0] + 1) * 1000 / SR for e in events]
    print(json.dumps({"file": path, "lufs": round(i, 2), "true_peak": round(tp, 2),
                      "target_lufs": preset["target_lufs"], "ceiling_db": preset["ceiling_db"],
                      "lufs_ok": ok_i, "peak_ok": ok_tp, "lufs_correction_db": round(preset["target_lufs"] - i, 2),
                      "overshoot_events": len(events),
                      "overshoot_max_ms": round(max(lens_ms), 2) if lens_ms else 0.0,
                      "overshoot_median_ms": round(float(np.median(lens_ms)), 2) if lens_ms else 0.0}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spans", nargs="?")
    ap.add_argument("--preset")
    ap.add_argument("--target", type=float)
    ap.add_argument("--ceiling", type=float)
    ap.add_argument("--verify")
    a = ap.parse_args()
    preset = load_preset(a.preset, a.target, a.ceiling)
    if a.verify:
        verify(a.verify, preset)
    else:
        polish(a.spans, preset)


if __name__ == "__main__":
    main()
