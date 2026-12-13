"""Find a music track's tick grid (tempo, 16th-note ticks, impacts, drops) in timeline frames.

Not WhisperX: WhisperX transcribes speech and has no notion of beats. This is onset detection with numpy:
spectral flux for the tempo, a high-passed transient envelope for the exact grid phase, loudness jumps for
impacts and drops. Assumes a steady tempo (most edit music); the fit error is reported so drift shows up.

    "$WHISPERX_PY" scripts/beat_grid.py analyze MUSIC.mp3 --fps 24 --source-offset 18 --record 0 \
        --out out/<stem>/<stem>.beats.json
        --source-offset  frames trimmed off the music's head on the timeline (the item's left offset)
        --record         timeline frame (0 = timeline start) where the music item starts
        --subdiv         ticks per beat (default: detected; 4 = 16ths, 2 = 8ths)
    "$WHISPERX_PY" scripts/beat_grid.py plan out/<stem>/<stem>.beats.json --start 702 --count 32 [--every 1]
        cut frames for an image run: one image per `every` ticks, starting on the tick nearest --start
    "$WHISPERX_PY" scripts/beat_grid.py markers out/<stem>/<stem>.beats.json [--min-level 2]
        a Python literal [(frame, color, name, note), ...] to paste into a Resolve run_script

Frames in the JSON are relative to the timeline start (0 = first frame), which is what Timeline.AddMarker takes.
"""
import argparse
import json
import subprocess
import sys

import numpy as np

SR = 22050
LEVELS = ["silent", "weak", "tick", "strong"]


def decode(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.float32)


def flux_envelope(x, hop=256, n=2048):
    """Spectral-flux onset strength, timestamped at the window centre."""
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    spec = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.r_[0, np.maximum(0, np.diff(spec, axis=0)).sum(1)]
    rate = SR / hop
    local = np.convolve(flux, np.ones(int(rate)) / int(rate), "same")
    times = (np.arange(len(flux)) * hop + n / 2) / SR
    return np.maximum(flux - local, 0), times, rate


def transient_envelope(x, hop=44):
    """2 ms log-energy rise of a first-difference high-pass: sharp at clicks, ticks and hats."""
    hp = np.r_[0, np.diff(x)]
    e = np.sqrt(np.convolve(hp ** 2, np.ones(hop) / hop, "same"))[::hop]
    lp = np.convolve(x, np.ones(100) / 100, "same")
    el = np.sqrt(np.convolve(lp ** 2, np.ones(hop) / hop, "same"))[::hop]
    return e, el, SR / hop


def estimate_tempo(env, rate, lo=70, hi=180):
    ac = np.correlate(env, env, "full")[len(env) - 1:]
    lags = np.arange(1, len(ac))
    bpm = 60 * rate / lags
    m = (bpm >= lo) & (bpm <= hi)
    return float(bpm[m][np.argmax(ac[1:][m])])


def rise_db(env, rate, t, before=0.024, after=0.033):
    i = int(round(t * rate))
    a = env[max(0, i - int(before * rate)):max(1, i - 1)].mean() + 1e-6
    b = env[i:i + int(after * rate) + 1].max(initial=0) + 1e-6
    return float(20 * np.log10(b / a))


def grid_score(smooth, ts, duration, bpm, subdiv, step=0.001):
    period = 60 / bpm / subdiv
    best = (-1.0, 0.0)
    for p in np.arange(0, period, step):
        score = float(np.interp(np.arange(p, duration, period), ts, smooth).sum())
        if score > best[0]:
            best = (score, float(p))
    return best


def fit_grid(e, rate, duration, bpm, subdiv):
    """Refine the tempo (+-1.5 %) and find the tick phase that maximises the transient energy on the grid.
    A whole-number BPM wins when it scores within 1 % of the best: tempo-refinement otherwise trades a tiny
    drift for a phase shift and lands every tick half a frame off."""
    smooth = np.convolve(np.maximum(np.r_[0, np.diff(np.log(e + 1e-5))], 0), np.ones(5) / 5, "same")
    ts = np.arange(len(smooth)) / rate
    cands = [(grid_score(smooth, ts, duration, b, subdiv, 0.004)[0], b) for b in np.linspace(bpm * 0.985, bpm * 1.015, 61)]
    b_best = max(cands)[1]
    s_best, p_best = grid_score(smooth, ts, duration, b_best, subdiv)
    b_int = round(b_best)
    s_int, p_int = grid_score(smooth, ts, duration, b_int, subdiv)
    if s_int >= 0.99 * s_best:
        b_best, p_best = float(b_int), p_int
    period = 60 / b_best / subdiv
    peaks = np.where(smooth > np.percentile(smooth, 97))[0] / rate
    resid = np.abs(((peaks - p_best + period / 2) % period) - period / 2)
    return float(b_best), float(p_best), float(np.median(resid) * 1000)


def pick_subdiv(e, rate, duration, bpm, phase_of):
    """Finest grid whose off-beat slots still carry real transients: 16ths, else 8ths, else quarters."""
    for subdiv in (4, 2):
        period, p = 60 / bpm / subdiv, phase_of(subdiv)
        rises = np.array([rise_db(e, rate, t) for t in np.arange(p, duration, period)])
        odd, even = np.median(rises[1::2]), np.median(rises[0::2])
        if odd >= 0.6 * even:
            return subdiv
    return 1


def analyze(a):
    x = decode(a.audio)
    duration = len(x) / SR
    env, _, frate = flux_envelope(x)
    bpm0 = estimate_tempo(env, frate)
    e, el, trate = transient_envelope(x)
    bpm, _, _ = fit_grid(e, trate, duration, bpm0, 4)
    if a.subdiv == 0:
        a.subdiv = pick_subdiv(e, trate, duration, bpm, lambda sd: fit_grid(e, trate, duration, bpm, sd)[1])
    bpm, phase, resid_ms = fit_grid(e, trate, duration, bpm, a.subdiv)
    period = 60 / bpm / a.subdiv

    def to_frame(t):
        return (t - a.source_offset / a.fps) * a.fps + a.record

    # loudness per frame (for impacts) and per bar (for drops)
    hop_f = SR / a.fps
    nfr = int(len(x) / hop_f)
    rms = np.array([np.sqrt(np.mean(x[int(i * hop_f):int((i + 1) * hop_f)] ** 2)) for i in range(nfr)])
    db = 20 * np.log10(rms + 1e-6)

    ticks = []
    t = phase
    k = 0
    while t < duration:
        hi = rise_db(e, trate, t)
        low = rise_db(el, trate, t)
        loud = float(db[min(int(t * a.fps), nfr - 1)])
        ticks.append({"i": k, "t": round(t, 4), "frame_exact": round(to_frame(t), 2), "frame": int(round(to_frame(t))),
                      "rise_db": round(hi, 1), "low_rise_db": round(low, 1), "loud_db": round(loud, 1)})
        t += period
        k += 1
    rises = np.array([tk["rise_db"] for tk in ticks])
    louds = np.array([tk["loud_db"] for tk in ticks])
    for tk in ticks:
        if tk["loud_db"] < louds.max() - 40:
            lvl = 0
        elif tk["rise_db"] >= max(9.0, np.percentile(rises, 70)):
            lvl = 3
        elif tk["rise_db"] >= 4.5:
            lvl = 2
        else:
            lvl = 1
        tk["level"] = LEVELS[lvl]

    # impacts: a frame's loudness against the level before any swell (frames i-10..i-4), >= impact_db,
    # strongest one kept per 2 beats, snapped to the nearest tick
    cands = []
    for i in range(10, nfr - 1):
        jump = max(db[i], db[i + 1]) - db[i - 10:i - 3].mean()
        if jump >= a.impact_db and db[i] > db.max() - 20 and db[i] >= db[i - 1]:
            cands.append((float(jump), i))
    impacts = []
    for jump, i in sorted(cands, reverse=True):
        tk = min(ticks, key=lambda q: abs(q["t"] - i / a.fps))
        if all(abs(tk["i"] - m["tick"]) > a.subdiv * 2 for m in impacts):
            impacts.append({"tick": tk["i"], "frame": tk["frame"], "t": tk["t"], "jump_db": round(jump, 1)})
    impacts.sort(key=lambda m: m["tick"])

    # drops: bars (4 beats) whose tick density or loudness jumps against the two bars before
    per_bar = a.subdiv * 4
    bars = []
    for b0 in range(0, len(ticks), per_bar):
        grp = ticks[b0:b0 + per_bar]
        bars.append({"first_tick": b0, "frame": grp[0]["frame"],
                     "density": sum(g["level"] in ("tick", "strong") for g in grp) / len(grp),
                     "loud_db": round(float(np.mean([g["loud_db"] for g in grp])), 1)})
    drops = []
    for j in range(2, len(bars)):
        prev = bars[j - 2:j]
        dd = bars[j]["density"] - np.mean([p["density"] for p in prev])
        dl = bars[j]["loud_db"] - np.mean([p["loud_db"] for p in prev])
        if dd >= 0.4 or dl >= 4:
            # the drop lands on the first strong tick of the bar (or the bar's first tick)
            grp = ticks[bars[j]["first_tick"]:bars[j]["first_tick"] + per_bar]
            first = next((g for g in grp if g["level"] == "strong"), grp[0])
            drops.append({"tick": first["i"], "frame": first["frame"], "density_jump": round(float(dd), 2),
                          "loud_jump_db": round(float(dl), 1)})

    out = {"audio": a.audio, "fps": a.fps, "source_offset": a.source_offset, "record": a.record,
           "bpm": round(bpm, 3), "subdiv": a.subdiv, "tick_s": round(period, 5),
           "tick_frames": round(period * a.fps, 4), "phase_s": round(phase, 4), "grid_error_ms": round(resid_ms, 1),
           "ticks": ticks, "impacts": impacts, "drops": drops, "bars": bars}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    print(f"tempo {bpm:.2f} BPM, tick {period * 1000:.1f} ms = {period * a.fps:.3f} frames @ {a.fps} fps, "
          f"phase {phase * 1000:.1f} ms, median onset-to-grid error {resid_ms:.1f} ms")
    whole = abs(period * a.fps - round(period * a.fps)) < 0.02
    print("ticks fall on whole frames" if whole else "ticks are NOT whole frames: cuts round to the nearest frame")
    chars = {"silent": " ", "weak": ".", "tick": "+", "strong": "#"}
    print("bar map (one char per tick; # strong, + tick, . weak; timeline frame of each bar):")
    for b in bars:
        grp = ticks[b["first_tick"]:b["first_tick"] + per_bar]
        if grp[0]["frame"] + (grp[-1]["frame"] - grp[0]["frame"]) < 0:
            continue
        print(f"  {b['frame']:6d}  [{''.join(chars[g['level']] for g in grp):{per_bar}s}]  {b['loud_db']:6.1f} dB")
    print("impacts:", ", ".join(f"{i['frame']} (+{i['jump_db']} dB)" for i in impacts) or "none")
    print("drops:", ", ".join(f"{d['frame']}" for d in drops) or "none")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def plan(a):
    g = load(a.beats)
    ticks = [t for t in g["ticks"] if t["frame"] >= 0]
    i0 = min(range(len(ticks)), key=lambda i: abs(ticks[i]["frame"] - a.start))
    cuts = [ticks[min(i0 + n * a.every, len(ticks) - 1)]["frame"] for n in range(a.count + 1)]
    print(json.dumps({"start": cuts[0], "end": cuts[-1], "cuts": cuts,
                      "durations": [b - c for c, b in zip(cuts, cuts[1:])]}))


def markers(a):
    g = load(a.beats)
    order = LEVELS.index
    out = []
    impact_frames = {i["frame"] for i in g["impacts"]}
    drop_frames = {d["frame"] for d in g["drops"]}
    for t in g["ticks"]:
        if t["frame"] < 0:
            continue
        if t["frame"] in drop_frames:
            out.append((t["frame"], "Red", "DROP", f"rise {t['rise_db']} dB"))
        elif t["frame"] in impact_frames:
            out.append((t["frame"], "Pink", "IMPACT", f"rise {t['rise_db']} dB"))
        elif order(t["level"]) >= a.min_level:
            out.append((t["frame"], "Yellow" if t["level"] == "strong" else "Cream", t["level"], f"rise {t['rise_db']} dB"))
    print(repr(out))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("analyze")
    s.add_argument("audio")
    s.add_argument("--fps", type=float, default=24)
    s.add_argument("--source-offset", type=float, default=0, help="frames trimmed off the music's head")
    s.add_argument("--record", type=float, default=0, help="timeline frame where the music item starts")
    s.add_argument("--subdiv", type=int, default=0, help="ticks per beat; 0 = detect (4, 2 or 1)")
    s.add_argument("--impact-db", type=float, default=7.0)
    s.add_argument("--out")
    s.set_defaults(fn=analyze)
    s = sub.add_parser("plan")
    s.add_argument("beats")
    s.add_argument("--start", type=int, required=True)
    s.add_argument("--count", type=int, required=True)
    s.add_argument("--every", type=int, default=1)
    s.set_defaults(fn=plan)
    s = sub.add_parser("markers")
    s.add_argument("beats")
    s.add_argument("--min-level", type=int, default=2, help="0 silent .. 3 strong")
    s.set_defaults(fn=markers)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
