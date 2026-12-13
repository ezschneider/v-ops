"""Propose a rough cut: tight speech pieces from a 10 ms loudness envelope + WhisperX words.

Taste (learned from the user's own trims of a first cut, 2026-12-13):
  - Cut every pause >= MIN_GAP, between AND inside sentences: tight jump cuts.
  - Head: HEAD s before the first word's sound starts. Inhales before a phrase are cut.
  - Tail: TAIL s after the last sound fades. No lingering room tone or breaths.
WhisperX word *ends* swallow the following silence, so tails come from the envelope.
WhisperX word *starts* are good, so they anchor heads past any breath that the
envelope merged into the piece. Islands with no transcribed words are dropped.

Usage (Git Bash, after `source scripts/env.sh`):
    "$WHISPERX_PY" scripts/propose_cuts.py raw/CLIP.mp4 [--words W.json] [--drop 2,5] [--out cuts.json]
Writes transcript/<stem>.cuts.json, prints a numbered list and the SPANS frame list for Resolve.
--drop removes pieces by number (rerun with the numbers from the first listing).
"""
import argparse
import json
import subprocess
from pathlib import Path

from paths import vfile

import numpy as np

HEAD, TAIL = 0.07, 0.15       # seconds of air kept before first / after last sound
THRESH_DB = -35.0             # 10 ms RMS above this = sound
MIN_GAP = 0.35                # pauses at least this long are cut
BREATH_LOOKBACK = 0.25        # head onset is searched from this long before the first word


def envelope(wav):
    import whisperx
    a = whisperx.load_audio(str(wav))  # 16 kHz mono float
    hop = 160                          # 10 ms
    n = len(a) // hop
    frames = a[: n * hop].reshape(n, hop)
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)  # dB per 10 ms


def islands(loud, min_gap):
    """Runs of sound, merging gaps shorter than min_gap. Returns [(start_idx, end_idx_excl)]."""
    idx = np.flatnonzero(loud)
    if not len(idx):
        return []
    out, s, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if (i - prev) * 0.01 >= min_gap:
            out.append((s, prev + 1))
            s = i
        prev = i
    out.append((s, prev + 1))
    return out


def probe(src):
    q = lambda e: subprocess.run(["ffprobe", "-v", "error", *e, "-of", "csv=p=0", src],
                                 capture_output=True, text=True).stdout.strip()
    num, den = q(["-select_streams", "v:0", "-show_entries", "stream=r_frame_rate"]).split("/")
    return float(q(["-show_entries", "format=duration"])), float(num) / float(den)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--words", default=None, help="default transcript/<stem>.words.json")
    ap.add_argument("--wav", default=None, help="16 kHz wav (default out/<stem>/<stem>_16k.wav)")
    ap.add_argument("--drop", default="")
    ap.add_argument("--out", default=None)
    ap.add_argument("--head", type=float, default=HEAD)
    ap.add_argument("--tail", type=float, default=TAIL)
    ap.add_argument("--thresh", type=float, default=THRESH_DB)
    ap.add_argument("--min-gap", type=float, default=MIN_GAP)
    a = ap.parse_args()

    stem = Path(a.src).stem
    data = json.loads(Path(a.words or f"transcript/{stem}.words.json").read_text(encoding="utf-8"))
    duration, fps = probe(a.src)
    wav = Path(a.wav) if a.wav else vfile(stem, "_16k.wav")
    db = envelope(wav)
    loud = db > a.thresh
    words = [w for w in data["words"] if w.get("start") is not None]

    pieces = []
    for s, e in islands(loud, a.min_gap):
        t0, t1 = s * 0.01, e * 0.01
        ws = [w for w in words if t0 - 0.1 <= w["start"] < t1]
        if not ws:
            continue  # breath, click, off-script murmur
        # skip an inhale merged into the island: first sound near the first word
        k = max(s, int((ws[0]["start"] - BREATH_LOOKBACK) * 100))
        while k < e and not loud[k]:
            k += 1
        pieces.append({"start": max(0.0, k * 0.01 - a.head),
                       "end": min(duration, t1 + a.tail),
                       "text": " ".join(w["word"] for w in ws)})
    for i in range(1, len(pieces)):  # never overlap: split the gap
        if pieces[i]["start"] < pieces[i - 1]["end"]:
            mid = (pieces[i]["start"] + pieces[i - 1]["end"]) / 2
            pieces[i - 1]["end"] = pieces[i]["start"] = mid

    drop = {int(x) for x in a.drop.split(",") if x.strip()}
    kept = [dict(p, start=round(p["start"], 3), end=round(p["end"], 3))
            for i, p in enumerate(pieces, 1) if i not in drop]
    spans = [(round(p["start"] * fps), round(p["end"] * fps)) for p in kept]
    spans = [(s, e) for s, e in spans if e > s]  # an empty span fails the whole Resolve append
    out = Path(a.out or f"transcript/{stem}.cuts.json")
    out.write_text(json.dumps({"source": data["source"], "fps": fps, "segments": kept,
                               "frames": spans}, ensure_ascii=False, indent=1), encoding="utf-8")

    for i, p in enumerate(pieces, 1):
        print(f"{i:2d}  {p['start']:6.2f}-{p['end']:6.2f}  {p['text']}{'  DROP' if i in drop else ''}")
    total = sum(e - s for s, e in spans)
    print(f"\n{len(spans)} pieces, {total / fps:.2f}s of {duration:.2f}s, fps {fps:g}, {total} frames -> {out}")
    print("SPANS =", spans)


if __name__ == "__main__":
    main()
