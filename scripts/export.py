"""Export: turn Resolve's ProRes master into the platform deliverables, name them, copy them to Downloads.

Resolve renders one ProRes 422 HQ master (Quick Export can't set size or bitrate from the API); ffmpeg
encodes every target from it, so the numbers are always the ones in export_presets.json:
    H.264 High, yuv420p 8-bit, 2-pass capped VBR, closed GOP of half the frame rate, 2 B-frames,
    BT.709 primaries/transfer/matrix, limited range, Lanczos scaling, MP4 +faststart,
    AAC-LC 384k 48 kHz from the master's PCM. Frame rate and audio level are never changed.
Then it verifies each file (size, fps, frame count, codec, color tags, bitrate, loudness vs the master).

Usage (Git Bash, after `source scripts/env.sh`):
    "$WHISPERX_PY" scripts/export.py out/<stem>/export/<stem>.master.mov [--name "Title"] [--4k] [--ad] [--only long|vertical|shorts4k] [--gpu] [--no-downloads]
Picks targets from the master's shape: landscape -> long; portrait -> vertical (+ shorts4k with --4k).
--ad marks a master rendered with the Music track muted (free music licences don't cover ads).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from fractions import Fraction
from pathlib import Path

PRESETS = json.loads(Path(__file__).with_name("export_presets.json").read_text(encoding="utf-8"))


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-count_frames",
                        "-select_streams", "v:0", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    v = json.loads(r.stdout)
    a = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-select_streams", "a:0", "-of", "json",
                                   str(path)], capture_output=True, text=True, check=True).stdout)["streams"]
    return v["streams"][0], (a[0] if a else None), v["format"]


def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                        "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], capture_output=True)
    s = r.stderr.decode("utf-8", "replace")
    s = s[s.rfind("Summary:"):]
    f = lambda pat: float(re.search(pat, s).group(1).replace("-inf", "-70"))
    return f(r"I:\s+(-?[\d.]+|-inf) LUFS"), f(r"Peak:\s+(-?[\d.]+|-inf) dBFS")


def slug(name):
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "video"


def encode(master, dst, t, fps, kbps, gpu):
    fr = PRESETS["video"]
    gop = max(1, round(float(fps) / 2))
    vf = (f"scale={t['w']}:{t['h']}:flags=lanczos+accurate_rnd+full_chroma_int:"
          f"in_color_matrix=bt709:out_color_matrix=bt709:out_range=tv,setsar=1,format=yuv420p")
    rate = ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * fr['maxrate_factor'])}k",
            "-bufsize", f"{int(kbps * fr['bufsize_factor'])}k"]
    tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
    base = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(master), "-map", "0:v:0", "-vf", vf,
            "-fps_mode", "passthrough", *tags]
    audio = ["-map", "0:a:0", "-c:a", "aac", "-b:a", f"{PRESETS['audio']['kbps']}k",
             "-ar", str(PRESETS["audio"]["sample_rate"]), "-ac", "2"]
    tail = ["-movflags", "+faststart"]
    if gpu:
        v = ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-multipass", "fullres",
             "-profile:v", "high", "-g", str(gop), "-bf", "2", "-strict_gop", "1", "-forced-idr", "1", *rate]
        subprocess.run([*base, *v, *audio, *tail, str(dst)], check=True)
        return
    x = ["-c:v", "libx264", "-preset", "slow", "-profile:v", "high", "-g", str(gop), "-bf", "2",
         "-x264-params", "open-gop=0:b-pyramid=0", *rate]
    with tempfile.TemporaryDirectory() as td:
        log = str(Path(td) / "pass")
        subprocess.run([*base, *x, "-pass", "1", "-passlogfile", log, "-an", "-f", "null", os.devnull], check=True)
        subprocess.run([*base, *x, "-pass", "2", "-passlogfile", log, *audio, *tail, str(dst)], check=True)


def verify(dst, t, fps, kbps, master_frames, master_loud):
    v, a, fmt = probe(dst)
    loud = loudness(dst)
    dur = float(fmt["duration"])
    vbr = int(v.get("bit_rate") or 0) / 1000
    checks = {
        "size": (int(v["width"]), int(v["height"])) == (t["w"], t["h"]),
        "codec": v["codec_name"] == "h264" and v.get("profile") == "High" and v["pix_fmt"] == "yuv420p",
        "fps": Fraction(v["r_frame_rate"]) == fps,
        "frames": int(v["nb_read_frames"]) == master_frames,
        "bt709": all(v.get(k) == "bt709" for k in ("color_primaries", "color_transfer", "color_space"))
                 and v.get("color_range") == "tv",
        "audio": a is not None and a["codec_name"] == "aac" and int(a["sample_rate"]) == PRESETS["audio"]["sample_rate"],
        "bitrate": 0.85 * kbps <= vbr <= 1.1 * kbps,
        "loudness": abs(loud[0] - master_loud[0]) <= 0.3,
    }
    return {"file": str(dst), "ok": all(checks.values()), "checks": checks,
            "video_kbps": round(vbr), "target_kbps": kbps, "audio_kbps": round(int(a["bit_rate"]) / 1000) if a else None,
            "duration_s": round(dur, 3), "frames": int(v["nb_read_frames"]), "lufs": loud[0], "true_peak_db": loud[1],
            "master_lufs": master_loud[0], "mb": round(Path(dst).stat().st_size / 2**20, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("master")
    ap.add_argument("--name", help="title for the file names (default: the master's stem)")
    ap.add_argument("--4k", dest="k4", action="store_true", help="portrait: also a 2160x3840 Shorts file")
    ap.add_argument("--ad", action="store_true", help="master was rendered with Music muted; tag files _ad")
    ap.add_argument("--only", choices=list(PRESETS["targets"]), action="append")
    ap.add_argument("--gpu", action="store_true", help="NVENC instead of x264 (faster, a bit less quality per bit)")
    ap.add_argument("--no-downloads", action="store_true")
    a = ap.parse_args()

    master = Path(a.master)
    v, au, _ = probe(master)
    assert au is not None, "master has no audio"
    w, h, fps = int(v["width"]), int(v["height"]), Fraction(v["r_frame_rate"])
    frames = int(v["nb_read_frames"])
    portrait = h > w
    names = a.only or (["vertical"] + (["shorts4k"] if a.k4 else []) if portrait else ["long"])
    hfr = float(fps) >= PRESETS["video"]["hfr_from_fps"]
    title = slug(a.name or master.name.split(".")[0])
    out_dir = master.resolve().parent  # out/<stem>/export/: the files sit next to their master
    master_loud = loudness(master)
    downloads = Path(os.environ["USERPROFILE"]) / "Downloads"
    report = {"master": str(master), "master_size": [w, h], "fps": str(fps), "frames": frames, "ad": a.ad,
              "encoder": "h264_nvenc" if a.gpu else "libx264", "no_downloads": a.no_downloads, "outputs": []}
    for n in names:
        t = PRESETS["targets"][n]
        if Fraction(t["w"], t["h"]) != Fraction(w, h):
            raise SystemExit(f"{n} is {t['w']}x{t['h']} but the master is {w}x{h}: different shape, "
                             f"not cropping or padding silently. Reframe in Resolve first.")
        kbps = t["kbps"]["hfr" if hfr else "std"]
        dst = out_dir / f"{title}_{n}_{t['w']}x{t['h']}{'_ad' if a.ad else ''}.mp4"
        print(f"encoding {dst.name} ({kbps / 1000:g} Mbps, {fps} fps)", flush=True)
        encode(master, dst, t, fps, kbps, a.gpu)
        r = verify(dst, t, fps, kbps, frames, master_loud)
        if r["ok"] and not a.no_downloads:
            r["downloads"] = str(shutil.copy2(dst, downloads / dst.name))
        report["outputs"].append(r)
    rep = out_dir / f"{title}{'_ad' if a.ad else ''}.export.json"
    rep.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    if not all(o["ok"] for o in report["outputs"]):
        raise SystemExit("verification failed: see checks above (failed files were not copied to Downloads)")


if __name__ == "__main__":
    main()
