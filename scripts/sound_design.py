"""Sound design: a sound-effects pack synthesized from code, cued to the graphics overlay.

    sound_design.py pack [--pack v1]                      # synthesize the pack -> out/sfx/<pack>/*.wav + pack.json
    sound_design.py cues <stem> [--preset reels]          # events -> out/<stem>/<stem>.sfx.json + preview bed + CUES
    sound_design.py verify <render.mov> <stem> --voice-ref <voice-only render.mov>   # level + sync on Resolve's render

No downloaded sounds: every effect is a function below (seeded, so a pack is identical on every machine).
Like the LUTs, the WAVs are build output (out/sfx/, never committed); tune the functions or the presets.

Reads
  out/<stem>/graphics/events.json   written by graphics.py build: caption groups and callouts in timeline seconds
  scripts/sfx_presets.json          which sound goes on which graphic event, and how loud
  scripts/audio_presets.json        the voice target (LUFS) the SFX levels are relative to

Levels are measured, never fixed: each sound's loudest momentary loudness (BS.1770, 400 ms) is stored in
pack.json, and a cue's clip gain = voice target + the preset's `rel_lu` - that loudness.
Every sound has an anchor (the instant it "lands"); a cue puts the anchor on the graphic's event.
"""
import argparse
import json
import subprocess
import wave
from pathlib import Path

from paths import graphics_dir, vfile

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
SR = 48000
PACK_PEAK_DB = -1.0


# ---------- dsp helpers ----------

def t_axis(dur):
    return np.arange(int(round(dur * SR))) / SR


def db(x):
    return 20 * np.log10(max(x, 1e-12))


def fade(x, fin=0.002, fout=0.004):
    n_in, n_out = int(fin * SR), int(fout * SR)
    x = x.copy()
    if n_in:
        x[:n_in] *= np.linspace(0, 1, n_in) ** 2
    if n_out:
        x[-n_out:] *= np.linspace(1, 0, n_out) ** 2
    return x


def sweep_phase(f0, f1, dur, curve="exp"):
    t = t_axis(dur)
    k = t / dur
    f = f0 * (f1 / f0) ** k if curve == "exp" else f0 + (f1 - f0) * k
    return 2 * np.pi * np.cumsum(f) / SR, f


def swept_noise(rng, dur, f0, f1, octaves=1.0):
    """White noise through a band-pass whose centre glides f0 -> f1 (log), done in the STFT domain."""
    n = int(round(dur * SR))
    x = rng.standard_normal(n + 2048)
    nper = 1024
    f, tt, Z = signal.stft(x, SR, nperseg=nper, noverlap=nper * 3 // 4)
    k = np.clip(tt / dur, 0, 1)
    centre = f0 * (f1 / f0) ** k
    lf = np.log2(np.maximum(f, 1.0))[:, None]
    mask = np.exp(-0.5 * ((lf - np.log2(centre)[None, :]) / (octaves / 2)) ** 2)
    _, y = signal.istft(Z * mask, SR, nperseg=nper, noverlap=nper * 3 // 4)
    return y[:n] / (np.abs(y[:n]).max() + 1e-12)


def pan(x, p):
    """Mono -> stereo, constant power. p: -1 (L) .. +1 (R), scalar or per-sample."""
    a = (np.asarray(p) + 1) * np.pi / 4
    return np.stack([x * np.cos(a), x * np.sin(a)], axis=1)


# ---------- the sounds (each returns stereo float, anchor seconds, about) ----------

def whoosh_in(rng):
    """Air rushing in: noise band gliding up, swelling to the anchor, quick tail. Drifts left -> right."""
    dur, peak = 0.66, 0.30
    t = t_axis(dur)
    x = swept_noise(rng, dur, 260, 3200, octaves=1.3)
    env = np.where(t < peak, (t / peak) ** 2.2, np.exp(-(t - peak) / 0.10))
    x = fade(x * env, 0.005, 0.02)
    return pan(x, np.linspace(-0.35, 0.35, len(x))), peak


def whoosh_out(rng):
    """Short reverse sweep for a graphic leaving: band gliding down, front-loaded, right -> centre."""
    dur, peak = 0.40, 0.06
    t = t_axis(dur)
    x = swept_noise(rng, dur, 2600, 380, octaves=1.1)
    env = np.where(t < peak, (t / peak) ** 1.5, np.exp(-(t - peak) / 0.09))
    x = fade(x * env, 0.004, 0.03)
    return pan(x, np.linspace(0.3, 0.0, len(x))), 0.0


def pop(rng):
    """Bubble pop: sine falling 1100 -> 320 Hz in 45 ms, a touch of 2nd harmonic and a 1 ms click."""
    dur = 0.14
    t = t_axis(dur)
    ph, _ = sweep_phase(1100, 320, dur)
    ph = np.where(t < 0.045, ph, ph[int(0.045 * SR)] + 2 * np.pi * 320 * (t - 0.045))
    body = (np.sin(ph) + 0.25 * np.sin(2 * ph)) * np.exp(-t / 0.028)
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0008)
    b, a = signal.butter(2, 2500, "highpass", fs=SR)
    x = fade(body + 0.35 * signal.lfilter(b, a, click), 0.0005, 0.01)
    return pan(x, 0.0), 0.0


def tick(rng):
    """Soft UI tick for a caption group: 2.2 kHz blip + a high noise flick, under 40 ms."""
    dur = 0.05
    t = t_axis(dur)
    blip = np.sin(2 * np.pi * 2200 * t) * np.exp(-t / 0.008)
    b, a = signal.butter(2, [3000, 7000], "bandpass", fs=SR)
    flick = signal.lfilter(b, a, rng.standard_normal(len(t))) * np.exp(-t / 0.003)
    x = fade(blip + 0.6 * flick / (np.abs(flick).max() + 1e-12), 0.0003, 0.008)
    return pan(x, 0.0), 0.0


def riser(rng):
    """Count-up riser: three-harmonic tone gliding 220 -> 880 Hz with an 18 Hz flutter and a rising
    noise band; swells and stops dead at the anchor (where the number lands)."""
    dur, end = 0.74, 0.70
    t = t_axis(dur)
    ph, _ = sweep_phase(220, 880, dur)
    tone = np.sin(ph) + 0.4 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph)
    trem = 0.75 + 0.25 * np.sin(2 * np.pi * 18 * t)
    air = swept_noise(rng, dur, 800, 6000, octaves=1.0)
    env = np.clip(t / end, 0, 1) ** 1.8 * (t < end) + (t >= end) * np.exp(-(t - end) / 0.006)
    x = fade((0.7 * tone * trem / 1.6 + 0.35 * air) * env, 0.01, 0.005)
    return pan(x, 0.0), end


def ding(rng):
    """Bright bell for a number landing: C6 with bell partials, ringing about a second."""
    dur, f0 = 1.2, 1046.5
    t = t_axis(dur)
    parts = [(1.0, 1.0, 0.45), (2.0, 0.5, 0.30), (2.76, 0.35, 0.18), (5.40, 0.18, 0.08), (8.93, 0.08, 0.04)]
    x = sum(a * np.sin(2 * np.pi * f0 * r * t + rng.uniform(0, 6.28)) * np.exp(-t / tau) for r, a, tau in parts)
    x = fade(x, 0.001, 0.05)
    return pan(x, 0.0), 0.0


def hit(rng):
    """Low cinematic hit: 75 -> 42 Hz body with a noise thump. For openings / big reveals."""
    dur = 0.9
    t = t_axis(dur)
    ph, _ = sweep_phase(75, 42, 0.25)
    ph = np.concatenate([ph, ph[-1] + 2 * np.pi * 42 * np.arange(1, len(t) - len(ph) + 1) / SR])
    body = np.tanh(1.6 * np.sin(ph)) * np.exp(-t / 0.28)
    b, a = signal.butter(2, 900, "lowpass", fs=SR)
    thump = signal.lfilter(b, a, rng.standard_normal(len(t))) * np.exp(-t / 0.03)
    x = fade(body + 1.5 * thump / (np.abs(thump).max() + 1e-12) * 0.5, 0.001, 0.08)
    return pan(x, 0.0), 0.0


SOUNDS = {f.__name__: f for f in (whoosh_in, whoosh_out, pop, tick, riser, ding, hit)}


# ---------- loudness ----------

def k_weight(x):
    """BS.1770 K-weighting at 48 kHz (the standard's own coefficients)."""
    b1, a1 = [1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585]
    b2, a2 = [1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621]
    return signal.lfilter(b2, a2, signal.lfilter(b1, a1, x, axis=0), axis=0)


def momentary_max(x):
    """Loudest 400 ms window (BS.1770 momentary, LUFS) of a stereo signal, 10 ms hop."""
    y = k_weight(np.pad(x, ((int(0.2 * SR), int(0.2 * SR)), (0, 0))))
    p = (y ** 2).sum(axis=1)
    w = int(0.4 * SR)
    c = np.concatenate([[0], np.cumsum(p)])
    ms = (c[w:] - c[:-w])[:: int(0.01 * SR)] / w
    return -0.691 + 10 * np.log10(ms.max() + 1e-12)


# ---------- wav io ----------

def write_wav(path, x):
    """Stereo float -> 24-bit PCM WAV."""
    q = np.clip(np.round(x * 8388607), -8388608, 8388607).astype("<i4")
    b = q.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(SR)
        w.writeframes(b)


def read_audio(path, start=0.0, dur=None):
    """Any file -> stereo float at 48 kHz, through ffmpeg."""
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start)] + (["-t", str(dur)] if dur else [])
    cmd += ["-i", str(path), "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, 2).astype(np.float64)


# ---------- commands ----------

def pack_dir(name):
    return ROOT / "out" / "sfx" / name


def make_pack(name, fps=30.0):
    d = pack_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    meta = {"pack": name, "sr": SR, "peak_db": PACK_PEAK_DB, "sounds": {}}
    for i, (sname, fn) in enumerate(SOUNDS.items()):
        x, anchor = fn(np.random.default_rng(1000 + i))
        # pad to whole frames (Resolve trims clips in frames) with silence at the end
        frame = SR / fps
        n = int(np.ceil(len(x) / frame) * frame)
        x = np.pad(x, ((0, n - len(x)), (0, 0)))
        x *= 10 ** (PACK_PEAK_DB / 20) / np.abs(x).max()
        write_wav(d / f"{sname}.wav", x)
        meta["sounds"][sname] = {"file": f"{sname}.wav", "anchor": anchor, "dur": round(len(x) / SR, 4),
                                 "mmax_lufs": round(momentary_max(x), 2), "about": fn.__doc__.split("\n")[0]}
        print(f"{sname:11} {len(x) / SR:5.2f}s  anchor {anchor:4.2f}s  loudest {meta['sounds'][sname]['mmax_lufs']:6.1f} LUFS(M)")
    (d / "pack.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"pack      {d.relative_to(ROOT).as_posix()}")
    return meta


def load_presets():
    return json.loads((ROOT / "scripts/sfx_presets.json").read_text(encoding="utf-8"))


def voice_target(audio_preset):
    ap = json.loads((ROOT / "scripts/audio_presets.json").read_text(encoding="utf-8"))
    return ap["presets"][audio_preset or ap["default"]]["target_lufs"]


def cues(stem, preset_name):
    allp = load_presets()
    preset_name = preset_name or allp["default"]
    pr = allp["presets"][preset_name]
    pk = pack_dir(pr["pack"])
    if not (pk / "pack.json").exists():
        make_pack(pr["pack"])
    pack = json.loads((pk / "pack.json").read_text(encoding="utf-8"))
    ev = json.loads((graphics_dir(stem) / "events.json").read_text(encoding="utf-8"))
    fps, dur = ev["fps"], ev["duration"]
    voice = voice_target(pr.get("audio_preset"))
    frames_total = int(round(dur * fps))

    want = []  # (event time s, sound, rel_lu, why)
    for c in ev["callouts"]:
        for r in pr["callouts"].get(c["kind"], []):
            at = c["start"] + (c["dur"] + r["at"] if r.get("from_end") else r["at"])
            want.append((at, r["sound"], r["rel_lu"], f"{c['id']} {c['kind']} {c['text']}"))
    cap = pr.get("captions")
    if cap:
        busy = [(c["start"] - cap["clear"], c["start"] + cap["clear"]) for c in ev["callouts"]]
        for i, g in enumerate(ev["captions"]):
            if i % cap.get("every", 1) or any(a <= g["start"] <= b for a, b in busy):
                continue
            want.append((g["start"] + cap.get("at", 0.0), cap["sound"], cap["rel_lu"], f"caption {g['text']}"))
    for r in pr.get("open", []):
        want.append((r["at"], r["sound"], r["rel_lu"], "opening"))

    out = []
    for at, sname, rel, why in sorted(want):
        s = pack["sounds"][sname]
        clip_frames = int(round(s["dur"] * fps))
        rec = int(round((at - s["anchor"]) * fps))
        skip = max(0, -rec)                       # sound would start before the timeline: trim its head
        end = min(clip_frames, frames_total - rec)  # and never past the end of the timeline
        if end - skip <= 0:
            continue
        gain = round(voice + rel - s["mmax_lufs"], 2)
        out.append({"sound": sname, "file": str(pk / s["file"]), "record": rec + skip, "start": skip, "end": end,
                    "gain_db": gain, "at": round(at, 3), "why": why})
    # a Resolve track can't hold overlapping clips: spread the cues over SFX lanes (first free lane wins)
    out.sort(key=lambda c: (c["record"], c["sound"]))
    lane_end = []
    for c in out:
        stop = c["record"] + c["end"] - c["start"]
        lane = next((k for k, e in enumerate(lane_end) if e <= c["record"]), len(lane_end))
        if lane == len(lane_end):
            lane_end.append(0)
        lane_end[lane] = stop
        c["lane"] = lane + 1
    res = {"stem": stem, "preset": preset_name, "pack": pr["pack"], "fps": fps, "frames": frames_total,
           "voice_lufs": voice, "track_name": allp.get("track_name", "SFX"), "lanes": len(lane_end), "cues": out}
    vfile(stem, ".sfx.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    # preview bed: what the SFX track will play (for listening and for level checks)
    bed = np.zeros((int(round(dur * SR)) + SR, 2))
    cache = {}
    for c in out:
        if c["sound"] not in cache:
            cache[c["sound"]] = read_audio(c["file"])
        x = cache[c["sound"]][int(c["start"] / fps * SR): int(c["end"] / fps * SR)] * 10 ** (c["gain_db"] / 20)
        i = int(round(c["record"] / fps * SR))
        bed[i:i + len(x)] += x[: len(bed) - i]
    bed = bed[: int(round(dur * SR))]
    write_wav(vfile(stem, ".sfx.wav"), bed)

    print(f"preset    {preset_name}  pack {pr['pack']}  voice {voice} LUFS  {len(out)} cues on {len(lane_end)} lanes")
    for c in out:
        print(f"  {c['record'] / fps:6.2f}s f{c['record']:<5} L{c['lane']} {c['sound']:11} {c['gain_db']:+6.1f} dB  {c['why']}")
    print(f"bed       out/{stem}/{stem}.sfx.wav  peak {db(np.abs(bed).max()):.1f} dBFS")
    print(f"LANES = {len(lane_end)}")
    print("CUES = " + json.dumps([[c["sound"], c["lane"], c["record"], c["start"], c["end"], c["gain_db"]] for c in out]))


def verify(render, stem, voice_ref):
    """Resolve's render minus a voice-only render of the same timeline = what the SFX tracks played.
    Compare it with the planned bed: level (dB) and sync (ms) per cue, plus mix peak and SFX vs voice."""
    plan = json.loads((vfile(stem, ".sfx.json")).read_text(encoding="utf-8"))
    fps = plan["fps"]
    mix, ref = read_audio(render), read_audio(voice_ref)
    bed = read_audio(vfile(stem, ".sfx.wav"))
    n = min(len(mix), len(ref), len(bed))
    mix, ref, bed = mix[:n], ref[:n], bed[:n]
    res = mix - ref
    rows, worst_db, worst_ms = [], 0.0, 0.0
    for c in plan["cues"]:
        a = int(round(c["record"] / fps * SR))
        b = min(n, a + int(round((c["end"] - c["start"]) / fps * SR)))
        pb, pr = bed[a:b], res[a:b]
        if not len(pb):
            continue
        L = int(2 * SR / fps)
        xc = signal.correlate(res[max(0, a - L):b + L].sum(1), pb.sum(1), mode="valid")
        lag = int(np.argmax(xc)) - (a - max(0, a - L))
        d_db = db(np.sqrt((pr ** 2).mean())) - db(np.sqrt((pb ** 2).mean()))
        worst_db, worst_ms = max(worst_db, abs(d_db)), max(worst_ms, abs(lag / SR * 1000))
        rows.append([round(a / SR, 2), c["sound"], round(d_db, 2), round(lag / SR * 1000, 1)])
    other = np.ones(n, bool)
    for c in plan["cues"]:
        a = int(round(c["record"] / fps * SR)); other[a:a + int(round((c["end"] - c["start"]) / fps * SR))] = False
    out = {"render": str(render), "cues": len(rows), "worst_level_diff_db": round(worst_db, 2),
           "worst_sync_ms": round(worst_ms, 2),
           "residual_outside_cues_dbfs": round(db(np.abs(res[other]).max()), 1),
           "mix_peak_dbfs": round(db(np.abs(mix).max()), 2), "voice_peak_dbfs": round(db(np.abs(ref).max()), 2),
           "sfx_peak_dbfs": round(db(np.abs(res).max()), 2), "per_cue [s, sound, dB, ms]": rows}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--pack", default="v1")
    c = sub.add_parser("cues")
    c.add_argument("stem")
    c.add_argument("--preset")
    v = sub.add_parser("verify")
    v.add_argument("render")
    v.add_argument("stem")
    v.add_argument("--voice-ref", required=True, help="a render of the same timeline without the SFX tracks")
    a = ap.parse_args()
    if a.cmd == "pack":
        make_pack(a.pack)
    elif a.cmd == "cues":
        cues(a.stem, a.preset)
    else:
        verify(a.render, a.stem, a.voice_ref)
