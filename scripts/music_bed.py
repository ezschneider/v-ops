"""Background music bed: cut a section of a track to the timeline's length, fade it, and solve its gain
so it sits a fixed loudness under the voice.

    music_bed.py map <track>                                   # loudness per second: pick a section
    music_bed.py prepare <stem> <track> [--start 5.5] [--preset reels]
    music_bed.py verify <render.mov> <stem> --ref <render without the music.mov>
    music_bed.py ending <track> --at 56.25 --out out/<stem>/<stem>.music-ending.wav [--preset stinger-room]
        [--stinger-at 38.0] [--preview 6]
        a stop on a strong hit + reverb tail (no fade-down): the bed ends at the hit's frame, this clip butts on

prepare reads out/<stem>/<stem>.timeline.json (frames, fps) and writes
  out/<stem>/<stem>.music.wav   the section, 48 kHz 24-bit stereo, faded in/out, at the track's own level
  out/<stem>/<stem>.music.json  start, length, measured LUFS and GAIN (the clip volume to set in Resolve)
The level is measured, never a fixed number: GAIN = voice target + rel_lu - the section's integrated loudness
(BS.1770). Presets live in scripts/music_presets.json. Downloaded tracks and licences stay in out/music/, shared by every video (never committed).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sound_design as sd  # noqa: E402  (shares the loudness and audio io code)
from paths import free, vfile  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SR = sd.SR


def integrated(x):
    """BS.1770 integrated loudness (400 ms blocks, 75 % overlap, absolute + relative gates)."""
    y = sd.k_weight(x)
    p = (y ** 2).sum(axis=1)
    w, hop = int(0.4 * SR), int(0.1 * SR)
    c = np.concatenate([[0], np.cumsum(p)])
    z = (c[w::hop][: (len(p) - w) // hop + 1] - c[: len(p) - w + 1: hop]) / w
    lk = -0.691 + 10 * np.log10(z + 1e-12)
    z = z[lk > -70]
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    z = z[-0.691 + 10 * np.log10(z) > rel]
    return -0.691 + 10 * np.log10(z.mean())


def presets():
    return json.loads((ROOT / "scripts/music_presets.json").read_text(encoding="utf-8"))


def loudness_map(track):
    x = sd.read_audio(track)
    y = sd.k_weight(x)
    p = (y ** 2).sum(1)
    c = np.concatenate([[0], np.cumsum(p)])
    w = 3 * SR
    vals = [-0.691 + 10 * np.log10((c[i + w] - c[i]) / w + 1e-12) for i in range(0, len(p) - w, SR)]
    print(f"{Path(track).name}: {len(x) / SR:.1f}s, integrated {integrated(x):.1f} LUFS; 3 s short-term per second:")
    for i in range(0, len(vals), 15):
        print("  " + " ".join(f"{j:3d}:{v:4.0f}" for j, v in enumerate(vals[i:i + 15], start=i)))


def prepare(stem, track, start, preset_name, out=None):
    allp = presets()
    preset_name = preset_name or allp["default"]
    pr = allp["presets"][preset_name]
    tl = json.loads((vfile(stem, ".timeline.json")).read_text(encoding="utf-8"))
    fps, frames = tl["fps"], tl["frames"]
    dur = frames / fps
    x = sd.read_audio(track, start, dur)
    n = int(round(dur * SR))
    if len(x) < n:
        raise SystemExit(f"track too short from {start}s: {len(x) / SR:.2f}s < {dur:.2f}s (pick an earlier --start)")
    x = x[:n].copy()
    fi, fo = int(pr["fade_in"] * SR), int(pr["fade_out"] * SR)
    x[:fi] *= np.linspace(0, 1, fi)[:, None] ** 2
    x[n - fo:] *= (np.linspace(1, 0, fo) ** 2)[:, None]
    ap = json.loads((ROOT / "scripts/audio_presets.json").read_text(encoding="utf-8"))
    voice = ap["presets"][pr.get("audio_preset") or ap["default"]]["target_lufs"]
    lufs = integrated(x)
    gain = round(voice + pr["rel_lu"] - lufs, 2)
    out = Path(out).resolve() if out else free(vfile(stem, ".music.wav"))  # -v2 when Resolve holds the old one
    sd.write_wav(out, x)
    meta = {"stem": stem, "preset": preset_name, "track": str(Path(track).resolve()), "start": start,
            "dur": round(dur, 3), "frames": frames, "fps": fps, "file": str(out), "section_lufs": round(lufs, 2),
            "voice_lufs": voice, "rel_lu": pr["rel_lu"], "gain_db": gain, "track_name": allp.get("track_name", "Music"),
            "peak_after_gain_dbfs": round(sd.db(np.abs(x).max()) + gain, 1)}
    vfile(stem, ".music.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps(meta, indent=1))


def hall_ir(rt60, tail, predelay, hf_damp, seed=7):
    """Synthetic stereo hall: a few early reflections, then decorrelated noise decaying to -60 dB at rt60.
    Highs decay faster (hf_damp = their rt60 as a fraction of the lows'), like a real room."""
    from scipy import signal
    rng = np.random.default_rng(seed)
    n = int(tail * SR)
    t = np.arange(n) / SR
    ir = np.zeros((n, 2))
    b_lo, a_lo = signal.butter(2, 3500, "lowpass", fs=SR)
    for ch in range(2):
        noise = rng.standard_normal(n)
        lo = signal.lfilter(b_lo, a_lo, noise)
        hi = noise - lo
        env_lo = np.exp(-6.91 * t / rt60)
        env_hi = np.exp(-6.91 * t / (rt60 * hf_damp))
        late = (lo * env_lo + 0.6 * hi * env_hi) * np.clip(t / 0.06, 0, 1)  # late field builds over 60 ms
        for d, g in ((0.011, 0.7), (0.019, 0.5), (0.029, 0.45), (0.041, 0.35)):  # early reflections
            i = int((d + 0.004 * ch) * SR)
            late[i] += g * 3
        ir[:, ch] = np.r_[np.zeros(int(predelay * SR)), late][:n]
    return ir / np.sqrt((ir ** 2).sum(axis=0, keepdims=True))


def ending(track, at, out, preset_name=None, stinger_at=None, preview=0.0):
    """A stop on a hit: the clip starts at `at` (the bed's cut, in the track's own seconds) and plays a hit for
    `hold` s, stops dead (a short anti-click ramp, never a fade-down), then an optional reverb tail rings on.
    The hit is the track at `at`, or the track at `stinger_at` (borrow the song's biggest impact for the end).
    `preview` > 0 also writes <out>-preview.wav with that many seconds of the track before `at`, for listening.
    NEEDS REFINING: no variant has been approved by ear yet (see music_presets.json endings._doc). Always send the
    previews first; never put an ending on a timeline unheard."""
    from scipy import signal
    allp = presets()["endings"]
    pr = allp[preset_name or allp["default"]]
    hold, tail = pr["hold"], pr["tail"]
    n_hold, n_tail = int(hold * SR), int(tail * SR)
    src = at if stinger_at is None else stinger_at
    pre = int(0.35 * SR) if stinger_at is None else 0  # the reverb also hears the beat leading into the hit
    x = sd.read_audio(track, max(0.0, src - pre / SR), pre / SR + hold + 0.05)
    dry = np.zeros((pre + n_hold + n_tail, 2))
    seg = x[: pre + n_hold].copy()
    r = int(pr.get("stop_ms", 6) / 1000 * SR)  # anti-click ramp only
    seg[-r:] *= np.linspace(1, 0, r)[:, None]
    dry[: len(seg)] = seg
    w = int(0.1 * SR)
    rms = lambda q: np.sqrt(np.mean(q ** 2)) + 1e-12  # noqa: E731
    if stinger_at is not None:  # match the borrowed hit to the bed's level at the cut
        bed = sd.read_audio(track, max(0.0, at - 1.0), 1.0)
        dry *= rms(bed) / rms(dry[: int(0.5 * SR)]) * 10 ** (pr.get("stinger_db", 0) / 20)
    hit_peak = np.abs(dry[pre: pre + int(0.15 * SR)]).max()
    if pr.get("hit_db") is not None:
        h, _ = sd.SOUNDS["hit"](np.random.default_rng(3))
        h = h / (np.abs(h).max() + 1e-12) * hit_peak * 10 ** (pr["hit_db"] / 20)
        dry[pre: pre + len(h)] += h[: len(dry) - pre]
    y = dry.copy()
    if pr.get("wet_db") is not None:
        ir = hall_ir(pr["rt60"], tail, pr["predelay"], pr["hf_damp"])
        wet = np.stack([signal.fftconvolve(dry[:, c], ir[:, c])[: len(dry)] for c in range(2)], axis=1)
        # wet level: its loudest 100 ms sits wet_db under the dry hit's 100 ms RMS
        hit_rms = rms(dry[pre: pre + w])
        wet_rms = max(rms(wet[i: i + w]) for i in range(pre, len(wet) - w, w // 2))
        y = dry + wet * hit_rms / wet_rms * 10 ** (pr["wet_db"] / 20)
    y = y[pre:]
    peak = np.abs(y).max()
    ceiling = 10 ** (-1 / 20)  # -1 dBFS: a hit layer adds peak the bed never had
    if peak > ceiling:
        y *= ceiling / peak
    out = free(Path(out).resolve())
    sd.write_wav(out, y)
    meta = {"track": str(Path(track).resolve()), "at": at, "stinger_at": stinger_at,
            "preset": preset_name or allp["default"], **pr, "file": str(out), "seconds": round(len(y) / SR, 3),
            "peak_dbfs": round(sd.db(np.abs(y).max()), 1)}
    if preview > 0:
        lead = sd.read_audio(track, max(0.0, at - preview), preview)
        pv = out.with_name(out.stem + "-preview.wav")
        sd.write_wav(pv, np.concatenate([lead, y]))
        meta["preview"] = str(pv)
    print(json.dumps(meta, indent=1))


def verify(render, stem, ref):
    """render - ref (same timeline without the music) = the music as Resolve played it."""
    meta = json.loads((vfile(stem, ".music.json")).read_text(encoding="utf-8"))
    mix, base = sd.read_audio(render), sd.read_audio(ref)
    n = min(len(mix), len(base))
    music = mix[:n] - base[:n]
    plan = sd.read_audio(meta["file"])[:n] * 10 ** (meta["gain_db"] / 20)
    m = integrated(music)
    xc = np.correlate(music[: 5 * SR, 0] + music[: 5 * SR, 1], (plan[: 5 * SR, 0] + plan[: 5 * SR, 1])[SR:2 * SR], "valid")
    lag_ms = (int(np.argmax(xc)) - SR) / SR * 1000
    print(json.dumps({"music_lufs": round(m, 2), "planned_lufs": round(meta["voice_lufs"] + meta["rel_lu"], 2),
                      "under_voice_lu": round(meta["voice_lufs"] - m, 2), "sync_ms": round(lag_ms, 2),
                      "mix_peak_dbfs": round(sd.db(np.abs(mix).max()), 2),
                      "ref_peak_dbfs": round(sd.db(np.abs(base).max()), 2),
                      "music_peak_dbfs": round(sd.db(np.abs(music).max()), 2)}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map")
    m.add_argument("track")
    p = sub.add_parser("prepare")
    p.add_argument("stem")
    p.add_argument("track")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--preset")
    p.add_argument("--out", help="bed wav path (default out/<stem>/<stem>.music.wav)")
    e = sub.add_parser("ending")
    e.add_argument("track")
    e.add_argument("--at", type=float, required=True, help="the stop hit, in seconds of the track itself")
    e.add_argument("--out", required=True)
    e.add_argument("--preset", help="an entry of music_presets.json endings")
    e.add_argument("--stinger-at", type=float, help="use the track's hit at this second as the final hit")
    e.add_argument("--preview", type=float, default=0.0, help="also write a preview with N s of lead-in")
    v = sub.add_parser("verify")
    v.add_argument("render")
    v.add_argument("stem")
    v.add_argument("--ref", required=True)
    a = ap.parse_args()
    if a.cmd == "map":
        loudness_map(a.track)
    elif a.cmd == "prepare":
        prepare(a.stem, a.track, a.start, a.preset, a.out)
    elif a.cmd == "ending":
        ending(a.track, a.at, a.out, a.preset, a.stinger_at, a.preview)
    else:
        verify(a.render, a.stem, a.ref)
