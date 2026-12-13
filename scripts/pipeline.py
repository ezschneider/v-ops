"""Run ledger for the edit-video pipeline: which step is next, what passed, and the automated gates.

    pipeline.py init <stem> --format reels|explainer|long-form|raw --source camera|screen [--straight] [--cleanup yes|no|offer]
                    [--adopt "Project/Timeline" --from <step>]   # a timeline the user already started: earlier steps skip
    pipeline.py status <stem>                      # table + the NEXT step and the skill that does it
    pipeline.py mark <stem> <step> pass|fail|skip [--note "..."]
    pipeline.py gate <stem> graphics|final         # file-based QA checks; marks the gate step pass/fail itself
    pipeline.py reopen <stem> <step> [--note ...]  # timeline changed: this step and every later one runs again

State lives in out/<stem>/<stem>.pipeline.json (never committed; scripts/paths.py has the folder layout). Steps run in order; a step failing twice means stop
and tell the user (CLAUDE.md working style).
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from paths import ROOT, export_dir, graphics_dir, vfile, video_dir

# (key, diagram label, how) in run order. Diagram numbers: 01 intake, 02 AI cut, 03 grade, 04 graphics, 05 sound,
# 06 review, 07 export, final.
STEPS = [
    ("intake",           "01 Intake",              "rough-cut §1 + classify format/source"),
    ("cut",              "02 AI cut",              "rough-cut §2-4 (approval checkpoint unless --straight)"),
    ("proof",            "02 proof gate",          "rough-cut §5: every value True on V1 and A1"),
    ("grade",            "03 Grade",               "color-grade §0-3"),
    ("graphics-plan",    "04a Plan",               "graphics-captions §1-2 + storyboard"),
    ("graphics-build",   "04b Build",              "graphics-captions §3-4 (render + place on V2 Graphics)"),
    ("graphics-gate",    "04c QA gate",            "pipeline.py gate <stem> graphics + get_image frames"),
    ("cleanup",          "05 Voice cleanup",       "audio-enhance §1-3 (opt-in)"),
    ("levels",           "05 Levels",              "audio-polish §1-5"),
    ("sfx",              "05 SFX",                 "sound-design §1-4"),
    ("music",            "05 Music",               "background-music §1-6"),
    ("review",           "06 Review",              "the user watches the timeline in Resolve and says go"),
    ("export",           "07 Export",              "export-video §1 (ProRes master from Resolve)"),
    ("final",            "Final",                  "export-video §2, then pipeline.py gate <stem> final"),
]
KEYS = [k for k, _, _ in STEPS]
FORMATS = ("reels", "explainer", "long-form", "raw")
MAX_FAILS = 2


def path(stem):
    return vfile(stem, ".pipeline.json")


def load(stem):
    p = path(stem)
    if not p.exists():
        sys.exit(f"no ledger for {stem}: run `pipeline.py init {stem} ...` first")
    return json.loads(p.read_text(encoding="utf-8"))


def save(stem, s):
    path(stem).write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")


def now():
    return datetime.now().isoformat(timespec="seconds")


def presets(fmt):
    """Preset per skill for a format. raw = lo-fi native TikTok: reels audio, no grade."""
    p = "reels" if fmt == "raw" else fmt
    return {"audio": p, "color": "autumn", "graphics": "reels", "sfx": "reels",
            "music": "explainer" if fmt == "explainer" else "reels"}


def cmd_init(a):
    if path(a.stem).exists() and not a.force:
        sys.exit(f"{path(a.stem).name} exists: `status` to resume, or --force to start the ledger over")
    steps = {k: {"status": "pending", "fails": 0, "notes": []} for k in KEYS}
    if a.source == "screen" or a.format == "raw":
        steps["grade"] = {"status": "skip", "fails": 0, "notes": [f"diagram: {a.source}/{a.format} skips the grade"]}
    if a.cleanup == "no":
        steps["cleanup"] = {"status": "skip", "fails": 0, "notes": ["user declined voice cleanup"]}
    if a.adopt:
        if not a.start or a.start == "intake":
            sys.exit("--adopt needs --from <step>: the first step v-ops runs on the user's timeline (not intake)")
        for k in KEYS[:KEYS.index(a.start)]:
            if steps[k]["status"] == "pending":
                steps[k] = {"status": "skip", "fails": 0, "notes": [f"adopted: done by the user in {a.adopt}"]}
    s = {"stem": a.stem, "format": a.format, "source": a.source, "straight": a.straight, "cleanup": a.cleanup,
         "adopt": a.adopt, "presets": presets(a.format), "created": now(), "steps": steps}
    save(a.stem, s)
    show(s)


def next_step(s):
    for k in KEYS:
        st = s["steps"][k]
        if st["status"] in ("pending", "fail"):
            return k
    return None


def show(s):
    print(f"{s['stem']}  format={s['format']}  source={s['source']}  straight={s['straight']}  "
          f"cleanup={s['cleanup']}  presets={json.dumps(s['presets'])}"
          + (f"\n  adopted timeline: {s['adopt']}" if s.get("adopt") else ""))
    for k, label, how in STEPS:
        st = s["steps"][k]
        mark = {"pass": "ok ", "skip": "-- ", "fail": "XX ", "pending": "   "}[st["status"]]
        last = f"  ({st['notes'][-1]})" if st["notes"] else ""
        print(f"  [{mark}] {label:<18} {k:<15}{last}")
    n = next_step(s)
    if n is None:
        print("DONE: every step passed or was skipped.")
        return
    st = s["steps"][n]
    if st["fails"] >= MAX_FAILS:
        print(f"STOP: {n} failed {st['fails']} times. Tell the user what failed; don't try again on your own.")
        return
    how = dict((k, h) for k, _, h in STEPS)[n]
    print(f"NEXT: {n} -> {how}")


def cmd_status(a):
    show(load(a.stem))


def record(stem, step, result, note=None):
    s = load(stem)
    if step not in KEYS:
        sys.exit(f"unknown step {step}; one of {KEYS}")
    i = KEYS.index(step)
    blocking = [k for k in KEYS[:i] if s["steps"][k]["status"] in ("pending", "fail")]
    if blocking and result == "pass":
        sys.exit(f"can't pass {step}: earlier steps not done: {blocking}")
    st = s["steps"][step]
    st["status"] = result
    if result == "fail":
        st["fails"] += 1
    st["notes"].append(f"{now()} {result}" + (f": {note}" if note else ""))
    save(stem, s)
    return s


def cmd_mark(a):
    show(record(a.stem, a.step, a.result, a.note))


def cmd_reopen(a):
    """The timeline changed (hand trims, a re-cut): this step and every later one that wasn't skipped runs again."""
    s = load(a.stem)
    for k in KEYS[KEYS.index(a.step):]:
        st = s["steps"][k]
        if st["status"] != "skip":
            st.update(status="pending", fails=0)
            st["notes"].append(f"{now()} reopened" + (f": {a.note}" if a.note else ""))
    save(a.stem, s)
    show(s)


def ffprobe(f):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=codec_name,profile,pix_fmt,nb_read_packets", "-of", "json", str(f)],
                       capture_output=True, text=True)
    return (json.loads(r.stdout or "{}").get("streams") or [{}])[0]


def gate_graphics(stem):
    fails, info = [], {}
    tl_f = vfile(stem, ".timeline.json")
    # newest overlay: an older timeline still using STEM.graphics.mov keeps it locked, so re-runs may be -v2, -v3...
    movs = sorted(video_dir(stem).glob(f"{stem}.graphics*.mov"), key=lambda f: f.stat().st_mtime)
    mov = movs[-1] if movs else vfile(stem, ".graphics.mov")
    info["file"] = mov.name
    chk = vfile(stem, ".check.json")
    ev = graphics_dir(stem) / "events.json"
    callouts = vfile(stem, ".callouts.json")
    for f in (tl_f, mov, chk, ev, callouts):
        if not f.exists():
            fails.append(f"missing {f.relative_to(ROOT)}")
    if fails:
        return fails, info
    tl = json.loads(tl_f.read_text(encoding="utf-8"))
    c = json.loads(chk.read_text(encoding="utf-8"))
    if not c.get("ok"):
        errs = [f.get("code") for part in ("lint", "runtime") for f in (c.get(part) or {}).get("findings", [])
                if f.get("severity") == "error"]
        fails.append(f"hyperframes check not ok: {errs or 'see ' + chk.name}")
    v = ffprobe(mov)
    info["overlay"] = v
    if v.get("codec_name") != "prores" or "a" not in (v.get("pix_fmt") or "").replace("yuv", ""):
        fails.append(f"overlay is not ProRes with alpha: {v.get('codec_name')}/{v.get('pix_fmt')}")
    frames = int(v.get("nb_read_packets") or 0)
    info["frames"] = {"overlay": frames, "timeline": tl["frames"]}
    if frames != tl["frames"]:
        fails.append(f"overlay has {frames} frames, timeline {tl['frames']}: rebuild from the live timeline")
    for older, newer in ((tl_f, mov), (callouts, mov)):
        if older.stat().st_mtime > newer.stat().st_mtime:
            fails.append(f"{older.name} is newer than {newer.name}: overlay is stale, rebuild")
    e = json.loads(ev.read_text(encoding="utf-8"))
    dur = tl["frames"] / tl["fps"]
    end = lambda x: x["end"] if "end" in x else x["start"] + x.get("dur", 0)
    caps = e.get("captions", [])
    co = sorted(e.get("callouts", []), key=lambda x: x["start"])
    late = [x.get("text") for x in caps + co if x["start"] < -0.01 or end(x) > dur + 0.05]
    if late:
        fails.append(f"events outside the timeline (0-{dur:.2f} s): {late}")
    if not caps:
        fails.append("no caption groups: the words didn't map onto the timeline")
    overlap = [(a["text"], b["text"]) for a, b in zip(co, co[1:]) if b["start"] < end(a)]
    if overlap:
        fails.append(f"callouts overlap: {overlap} (never two at once)")
    info["events"] = {"captions": len(caps), "callouts": len(co)}
    return fails, info


def gate_final(stem):
    fails, info = [], {}
    since = datetime.fromisoformat(load(stem)["created"]).timestamp()  # only this run's exports, not older tests
    reps = [r for r in export_dir(stem).glob("*.export.json") if r.stat().st_mtime >= since
            and Path(json.loads(r.read_text(encoding="utf-8")).get("master", "")).name.startswith(f"{stem}.master")]
    if not reps:
        return [f"no export report in out/{stem}/export"], info
    reps.sort(key=lambda r: r.stat().st_mtime)
    latest = {}  # the newest report per cut (normal / ad)
    for r in reps:
        latest[bool(json.loads(r.read_text(encoding="utf-8")).get("ad"))] = r
    if False not in latest:
        fails.append("only an ad cut was exported: the normal cut is missing")
    for rp in latest.values():
        rep = json.loads(rp.read_text(encoding="utf-8"))
        master = Path(rep["master"]) if Path(rep["master"]).is_absolute() else ROOT / rep["master"]
        if master.exists() and master.stat().st_mtime > rp.stat().st_mtime:
            fails.append(f"{master.name} is newer than {rp.name}: re-run export.py")
        for o in rep["outputs"]:
            name = Path(o["file"]).name
            bad = [k for k, ok in o.get("checks", {}).items() if not ok]
            if not o.get("ok"):
                fails.append(f"{name}: failed {bad}")
            elif not rep.get("no_downloads", False) and not Path(o.get("downloads", "")).is_file():
                fails.append(f"{name}: passed but is not in Downloads")
            info[name] = {"mb": o.get("mb"), "kbps": o.get("video_kbps"), "lufs": o.get("lufs"),
                          "peak": o.get("true_peak_db")}
    return fails, info


def cmd_gate(a):
    fails, info = {"graphics": gate_graphics, "final": gate_final}[a.which](a.stem)
    step = {"graphics": "graphics-gate", "final": "final"}[a.which]
    print(json.dumps({"gate": a.which, "ok": not fails, "defects": fails, "info": info}, indent=1))
    record(a.stem, step, "fail" if fails else "pass", "; ".join(fails) if fails else "automated gate passed")
    show(load(a.stem))
    sys.exit(1 if fails else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("stem")
    i.add_argument("--format", choices=FORMATS, default="reels")
    i.add_argument("--source", choices=("camera", "screen"), default="camera")
    i.add_argument("--straight", action="store_true", help="user said put it straight on the timeline")
    i.add_argument("--cleanup", choices=("yes", "no", "offer"), default="offer")
    i.add_argument("--adopt", metavar="PROJECT/TIMELINE", help="work on a timeline the user already started")
    i.add_argument("--from", dest="start", choices=KEYS, help="with --adopt: the first step to run")
    i.add_argument("--force", action="store_true"); i.set_defaults(fn=cmd_init)
    s = sub.add_parser("status"); s.add_argument("stem"); s.set_defaults(fn=cmd_status)
    m = sub.add_parser("mark"); m.add_argument("stem"); m.add_argument("step", choices=KEYS)
    m.add_argument("result", choices=("pass", "fail", "skip")); m.add_argument("--note"); m.set_defaults(fn=cmd_mark)
    r = sub.add_parser("reopen"); r.add_argument("stem"); r.add_argument("step", choices=KEYS)
    r.add_argument("--note"); r.set_defaults(fn=cmd_reopen)
    g = sub.add_parser("gate"); g.add_argument("stem"); g.add_argument("which", choices=("graphics", "final"))
    g.set_defaults(fn=cmd_gate)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
