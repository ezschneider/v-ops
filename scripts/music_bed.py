"""Background music bed: cut a section of a track to the timeline's length, fade it, and solve its gain
so it sits a fixed loudness under the voice.

    music_bed.py map <track>                                   # loudness per second: pick a section
    music_bed.py prepare <stem> <track> [--start 5.5] [--preset reels]
    music_bed.py verify <render.mov> <stem> --ref <render without the music.mov>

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
    v = sub.add_parser("verify")
    v.add_argument("render")
    v.add_argument("stem")
    v.add_argument("--ref", required=True)
    a = ap.parse_args()
    if a.cmd == "map":
        loudness_map(a.track)
    elif a.cmd == "prepare":
        prepare(a.stem, a.track, a.start, a.preset, a.out)
    else:
        verify(a.render, a.stem, a.ref)
