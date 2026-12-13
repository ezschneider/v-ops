"""Build a HyperFrames graphics overlay (captions + callouts) for a cut timeline, in a named graphics style.

    graphics.py build <stem> [--style reels]
    graphics.py styles

Reads
  out/<stem>/<stem>.timeline.json   V1 items of the Resolve timeline (dumped by the skill's step 1)
  transcript/<stem>.words.json       WhisperX words, in source seconds
  out/<stem>/<stem>.callouts.json   optional: [{"kind": "tag"|"stat", "at": "<word>", ...}]
  graphics-styles/<style>/           style.json (+ any template overriding the base style's)
Writes the HyperFrames project out/<stem>/graphics/ (index.html, compositions/*.html),
out/<stem>/graphics/words.timeline.json (words in timeline seconds) and
out/<stem>/graphics/events.json (when each caption group and callout appears: the sound-design cue source).

Callout kinds:
  {"kind": "tag",  "at": "Araponga", "label": "Ave", "text": "Araponga", "dur": 2.4}
  {"kind": "stat", "at": "100", "value": 100, "unit": "dB", "label": "o canto passa de", "dur": 2.6}
  optional "nth" (1-based occurrence of the word), "offset" (s, added to the start).

Styles: graphics-styles/<name>/style.json holds canvas, grouping and tokens. Templates (index.html,
captions.html, tag.html, stat.html) are looked up in the style's folder, then in the style it "extends"
(recursively), so a style can change only tokens, or replace any one template. Placeholders are {{token}}.
"""
import argparse
import html
import json
import re
import shutil
from pathlib import Path

from paths import graphics_dir, vfile

ROOT = Path(__file__).resolve().parent.parent
STYLES = ROOT / "graphics-styles"
PUNCT_END = re.compile(r"[.?!,;:]$")
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def norm(w):
    return re.sub(r"[^\w]", "", w.lower())


# ---------- styles ----------

def deep_merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_style(name):
    """Resolve a style through its "extends" chain. Returns (merged style, template search dirs)."""
    chain, n = [], name
    while n:
        d = STYLES / n
        if not d.is_dir():
            raise SystemExit(f"no graphics style {n!r} in graphics-styles/ (have: {', '.join(list_styles())})")
        f = d / "style.json"
        s = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        chain.append((d, s))
        n = s.get("extends")
    style = {}
    for _, s in reversed(chain):
        style = deep_merge(style, s)
    style["name"] = name
    return style, [d for d, _ in chain]


def template(dirs, fname):
    for d in dirs:
        if (d / fname).exists():
            return (d / fname).read_text(encoding="utf-8")
    raise SystemExit(f"template {fname} not found in {[d.name for d in dirs]}")


def fill(tpl, values, fname):
    missing = sorted({k for k in PLACEHOLDER.findall(tpl) if k not in values})
    if missing:
        raise SystemExit(f"{fname}: no value for {missing} (add them to the style's tokens)")
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), tpl)


def list_styles():
    return sorted(d.name for d in STYLES.iterdir() if d.is_dir() and not d.name.startswith("_"))


# ---------- words ----------

def load_words(path):
    words = json.loads(Path(path).read_text(encoding="utf-8"))["words"]
    # WhisperX leaves numbers/symbols without timings: interpolate from neighbours
    for i, w in enumerate(words):
        if "start" not in w:
            prev = next((words[j]["end"] for j in range(i - 1, -1, -1) if "end" in words[j]), 0.0)
            nxt = next((words[j]["start"] for j in range(i + 1, len(words)) if "start" in words[j]), prev + 0.3)
            w["start"], w["end"] = prev, max(prev + 0.05, nxt)
    return words


def map_to_timeline(words, tl):
    """Source seconds -> timeline seconds through the V1 items. Words outside every kept piece are dropped."""
    fps = tl["fps"]
    out = []
    for w in words:
        s, e = w["start"] * fps, w["end"] * fps
        for k, it in enumerate(tl["items"]):
            a, b = it["src_in"], it["src_in"] + (it["end"] - it["start"])
            lo, hi = max(s, a), min(e, b)
            if hi - lo >= 1 or (a <= s < b):  # overlaps the kept piece by >= 1 frame
                t0 = (it["start"] + max(lo, a) - a) / fps
                t1 = (it["start"] + min(max(hi, lo + 1), b) - a) / fps
                out.append({"text": w["word"], "start": round(t0, 3), "end": round(t1, 3), "item": k})
                break
    return out


def group_words(words, max_words, break_gap):
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (len(cur) >= max_words or PUNCT_END.search(w["text"]) or nxt is None
               or nxt["item"] != w["item"] or nxt["start"] - w["end"] >= break_gap)
        if brk:
            groups.append(cur)
            cur = []
    return groups


def find_word(words, target, nth=1):
    hits = [w for w in words if norm(w["text"]) == norm(target)]
    if len(hits) < nth:
        raise SystemExit(f"callout word not found in the cut: {target!r} (nth={nth})")
    return hits[nth - 1]


# ---------- build ----------

def build(stem, style_name):
    style_name = style_name or json.loads((STYLES / "index.json").read_text(encoding="utf-8"))["default"]
    st, dirs = load_style(style_name)
    W, H = st["canvas"]["width"], st["canvas"]["height"]
    gp = st["grouping"]
    tok = dict(st["tokens"])
    tok.update(width=W, height=H, pad_x=(W - tok["max_text_width"]) // 2,
               uppercase_css="text-transform: uppercase;" if tok.get("uppercase") else "")
    up = (lambda s: s.upper()) if tok.get("uppercase") else (lambda s: s)

    tl = json.loads((vfile(stem, ".timeline.json")).read_text(encoding="utf-8"))
    fps = tl["fps"]
    dur = round(tl["frames"] / fps, 3)
    words = map_to_timeline(load_words(ROOT / f"transcript/{stem}.words.json"), tl)
    proj = graphics_dir(stem)
    if (proj / "compositions").exists():
        shutil.rmtree(proj / "compositions")
    (proj / "compositions").mkdir(parents=True, exist_ok=True)
    (proj / "words.timeline.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
    (proj / "hyperframes.json").write_text(json.dumps({
        "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
        "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
        "media": {"autoProxy": True}, "authoringSkill": "hyperframes"}, indent=2), encoding="utf-8")
    (proj / "meta.json").write_text(json.dumps({"id": stem, "name": f"{stem} graphics", "style": style_name},
                                               indent=2), encoding="utf-8")

    # captions
    groups = group_words(words, gp["max_words"], gp["break_gap"])
    data, markup = [], []
    for gi, g in enumerate(groups):
        ws = [words[i] for i in g]
        nxt = words[groups[gi + 1][0]]["start"] if gi + 1 < len(groups) else dur
        end = round(min(ws[-1]["end"] + gp["group_tail"], nxt, dur), 3)
        texts = [up(w["text"].strip(" ,;:")) for w in ws]
        data.append({"start": ws[0]["start"], "end": end, "text": " ".join(texts),
                     "words": [{"start": w["start"]} for w in ws]})
        spans = "".join(f'<span class="cap-word" id="cap-{gi}-{wi}"><span class="cap-bg"></span>'
                        f'<span class="cap-txt">{html.escape(t)}</span></span>' for wi, t in enumerate(texts))
        markup.append(f'  <div class="cap-group" id="cap-{gi}">{spans}</div>')
    (proj / "compositions/captions.html").write_text(fill(template(dirs, "captions.html"), {
        **tok, "groups": "\n".join(markup), "data": json.dumps(data, ensure_ascii=False)}, "captions.html"),
        encoding="utf-8")
    hosts = [f'<div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" '
             f'data-start="0" data-duration="{dur}" data-track-index="1" data-track-kind="captions" '
             f'data-width="{W}" data-height="{H}" style="z-index: 2"></div>']

    # callouts
    cpath = vfile(stem, ".callouts.json")
    callouts = json.loads(cpath.read_text(encoding="utf-8")) if cpath.exists() else []
    placed = []
    for ci, c in enumerate(callouts):
        cid = f"callout{ci + 1}"
        w = find_word(words, c["at"], c.get("nth", 1))
        start = round(max(0.0, w["start"] - gp["callout_lead"] + c.get("offset", 0.0)), 3)
        cdur = round(min(c.get("dur", 2.4), dur - start), 3)
        vals = {**tok, "id": cid, "duration": cdur, "label": html.escape(c.get("label", "")),
                "text": html.escape(str(c.get("text", ""))), "unit": html.escape(c.get("unit", "")),
                "value": int(c.get("value", 0))}
        fname = f"{c['kind']}.html"
        (proj / f"compositions/{cid}.html").write_text(fill(template(dirs, fname), vals, fname), encoding="utf-8")
        hosts.append(f'<div id="{cid}" data-composition-id="{cid}" data-composition-src="compositions/{cid}.html" '
                     f'data-start="{start}" data-duration="{cdur}" data-track-index="2" data-track-kind="graphics" '
                     f'data-width="{W}" data-height="{H}" style="z-index: 3"></div>')
        placed.append((cid, c["kind"], c.get("text") or c.get("value"), start, cdur))
    (proj / "events.json").write_text(json.dumps({
        "fps": fps, "duration": dur, "style": style_name,
        "captions": [{"start": d["start"], "end": d["end"], "text": d["text"]} for d in data],
        "callouts": [{"id": p[0], "kind": p[1], "text": str(p[2]), "start": p[3], "dur": p[4]} for p in placed]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    (proj / "index.html").write_text(fill(template(dirs, "index.html"), {
        "width": W, "height": H, "duration": dur, "fps": int(round(fps)), "hosts": "\n".join(hosts)}, "index.html"),
        encoding="utf-8")
    print(f"project   {proj.relative_to(ROOT).as_posix()}  style {style_name}  {W}x{H} {fps:g} fps  {dur}s")
    print(f"words     {len(words)} on the cut, {len(groups)} caption groups")
    for c in placed:
        print(f"callout   {c[0]} {c[1]} {c[2]!s:24} at {c[3]:.2f}s for {c[4]:.2f}s")


def styles():
    idx = json.loads((STYLES / "index.json").read_text(encoding="utf-8"))
    for n in list_styles():
        st, dirs = load_style(n)
        mark = "*" if n == idx["default"] else " "
        print(f"{mark} {n:12} {st['canvas']['width']}x{st['canvas']['height']}  "
              f"templates: {' > '.join(d.name for d in dirs)}  {st.get('about', '')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("stem")
    b.add_argument("--style")
    sub.add_parser("styles")
    a = ap.parse_args()
    build(a.stem, a.style) if a.cmd == "build" else styles()
