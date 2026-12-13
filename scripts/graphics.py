"""Build a HyperFrames graphics overlay (captions + callouts) for a cut timeline.

    graphics.py build <stem> [--preset reels]

Reads
  out/<stem>.timeline.json         V1 items of the Resolve timeline (dumped by the skill's step 1)
  transcript/<stem>.words.json     WhisperX words, in source seconds
  out/graphics/<stem>.callouts.json  optional: [{"kind": "tag"|"stat", "at": "<word>", ...}]
Writes the HyperFrames project out/graphics/<stem>/ (index.html, compositions/*.html)
and out/graphics/<stem>/words.timeline.json (words in timeline seconds).

Callout kinds:
  {"kind": "tag",  "at": "Araponga", "label": "Ave", "text": "Araponga", "dur": 2.4}
  {"kind": "stat", "at": "100", "value": 100, "unit": "dB", "label": "o canto passa de", "dur": 2.6}
  optional "nth" (1-based occurrence of the word), "offset" (s, added to the start).
"""
import argparse
import html
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUNCT_END = re.compile(r"[.?!,;:]$")


def norm(w):
    return re.sub(r"[^\w]", "", w.lower())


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


def group_words(words, max_words):
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (len(cur) >= max_words or PUNCT_END.search(w["text"]) or nxt is None
               or nxt["item"] != w["item"] or nxt["start"] - w["end"] >= 0.15)
        if brk:
            groups.append(cur)
            cur = []
    return groups


def find_word(words, target, nth=1):
    hits = [w for w in words if norm(w["text"]) == norm(target)]
    if len(hits) < nth:
        raise SystemExit(f"callout word not found in the cut: {target!r} (nth={nth})")
    return hits[nth - 1]


HEAD = """<!doctype html>
<html lang="pt">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={W}, height={H}" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {W}px; height: {H}px; overflow: hidden; background: transparent; }}
#root {{ position: relative; width: 100%; height: 100%; background: transparent; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{DUR}" data-fps="{FPS}" data-width="{W}" data-height="{H}">
{HOSTS}
</div>
<script>
  const tl = gsap.timeline({{ paused: true }});
  window.__timelines["main"] = tl;
</script>
</body>
</html>
"""

CAPTIONS = """<template>
<style>
#root {{ position: absolute; inset: 0; pointer-events: none; }}
.cap-group {{
  position: absolute; left: 0; width: 100%; bottom: {BOTTOM}px;
  display: flex; flex-wrap: wrap; justify-content: center; align-items: flex-end;
  gap: 6px 14px; padding: 0 {PADX}px; opacity: 0; visibility: hidden; overflow: visible;
}}
.cap-word {{
  position: relative; display: inline-block; padding: 4px 14px 8px;
  font-family: "{FONT}", sans-serif; font-weight: {WEIGHT}; line-height: 1;
  {UPPER} color: {TEXT}; letter-spacing: 0.01em;
  text-shadow: 0 6px 22px rgba(0,0,0,0.55);
  transform-origin: 50% 60%; isolation: isolate;
}}
.cap-bg {{
  position: absolute; inset: 0; border-radius: 14px; background: {ACCENT};
  box-shadow: 0 10px 28px rgba(0,0,0,0.35); opacity: 0; transform: scaleX(0);
  transform-origin: 0% 50%; z-index: -1;
}}
.cap-txt {{ position: relative; z-index: 1; --sk: #000; -webkit-text-stroke: 10px var(--sk); paint-order: stroke fill; }}
</style>
<div id="root" data-composition-id="captions" data-width="{W}" data-height="{H}">
{GROUPS}
</div>
<script>
(function () {{
  const G = {DATA};
  const tl = gsap.timeline({{ paused: true }});
  const fit = (text, size, n) => (window.__hyperframes && window.__hyperframes.fitTextFontSize)
    ? window.__hyperframes.fitTextFontSize(text, {{ fontFamily: "{FONT}", fontWeight: {WEIGHT}, maxWidth: ({MAXW} - 42 * n) / 1.1, baseFontSize: size, minFontSize: {MINFS} }}).fontSize
    : size;
  G.forEach((g, gi) => {{
    const el = document.getElementById("cap-" + gi);
    const fs = fit(g.text, {FS}, g.words.length);
    el.querySelectorAll(".cap-word").forEach((w) => (w.style.fontSize = fs + "px"));
    tl.set(el, {{ visibility: "visible" }}, g.start);
    tl.fromTo(el, {{ opacity: 0, y: 18, scale: 0.92 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.14, ease: "back.out(2)" }}, g.start);
    g.words.forEach((w, wi) => {{
      const word = document.getElementById("cap-" + gi + "-" + wi);
      const bg = word.querySelector(".cap-bg"), txt = word.querySelector(".cap-txt");
      tl.fromTo(bg, {{ opacity: 0, scaleX: 0 }}, {{ opacity: 1, scaleX: 1, duration: 0.10, ease: "power3.out" }}, w.start);
      tl.fromTo(txt, {{ color: "{TEXT}", "--sk": "#000000" }}, {{ color: "{ACCENT_TEXT}", "--sk": "{ACCENT}", duration: 0.06 }}, w.start);
      tl.fromTo(word, {{ scale: 1 }}, {{ scale: 1.08, duration: 0.08, ease: "power2.out" }}, w.start);
      if (wi < g.words.length - 1) {{
        const off = g.words[wi + 1].start;
        tl.to(bg, {{ opacity: 0, duration: 0.06 }}, off);
        tl.to(txt, {{ color: "{TEXT}", "--sk": "#000000", duration: 0.06 }}, off);
        tl.to(word, {{ scale: 1, duration: 0.08 }}, off);
      }}
    }});
    tl.to(el, {{ opacity: 0, duration: 0.06, ease: "power2.in" }}, g.end - 0.06);
    tl.set(el, {{ opacity: 0, visibility: "hidden" }}, g.end);
  }});
  window.__timelines["captions"] = tl;
}})();
</script>
</template>
"""

TAG = """<template>
<style>
#root {{ position: absolute; inset: 0; pointer-events: none; }}
#{ID}-card {{
  position: absolute; left: 0; width: 100%; top: {TOP}px;
  display: flex; justify-content: center;
}}
#{ID}-pill {{
  display: flex; align-items: center; gap: 18px; padding: 18px 34px 18px 22px;
  border-radius: 999px; background: {CARD}; box-shadow: 0 14px 40px rgba(0,0,0,0.40);
  border: 2px solid rgba(255,182,39,0.55);
}}
#{ID}-dot {{ width: 22px; height: 22px; border-radius: 50%; background: {ACCENT}; box-shadow: 0 0 18px {ACCENT}; }}
#{ID}-label {{ font-family: "{FONT}", sans-serif; font-weight: 700; font-size: 30px; letter-spacing: 0.18em;
  text-transform: uppercase; color: {ACCENT}; }}
#{ID}-text {{ font-family: "{FONT}", sans-serif; font-weight: {WEIGHT}; font-size: 54px; color: #fff; line-height: 1.05; }}
</style>
<div id="root" data-composition-id="{ID}" data-width="{W}" data-height="{H}">
  <div id="{ID}-card">
    <div id="{ID}-pill">
      <div id="{ID}-dot"></div>
      <div id="{ID}-label">{LABEL}</div>
      <div id="{ID}-text">{TEXT}</div>
    </div>
  </div>
</div>
<script>
(function () {{
  const tl = gsap.timeline({{ paused: true }});
  tl.fromTo("#{ID}-pill", {{ opacity: 0, y: -40, scale: 0.85 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.40, ease: "back.out(1.8)" }}, 0);
  tl.fromTo("#{ID}-dot", {{ scale: 0 }}, {{ scale: 1, duration: 0.3, ease: "back.out(3)" }}, 0.15);
  tl.fromTo("#{ID}-text", {{ opacity: 0, x: -16 }}, {{ opacity: 1, x: 0, duration: 0.3, ease: "power2.out" }}, 0.18);
  tl.to("#{ID}-pill", {{ opacity: 0, y: -24, duration: 0.30, ease: "power2.in" }}, {DUR} - 0.32);
  window.__timelines["{ID}"] = tl;
}})();
</script>
</template>
"""

STAT = """<template>
<style>
#root {{ position: absolute; inset: 0; pointer-events: none; }}
#{ID}-wrap {{ position: absolute; left: 0; width: 100%; top: {TOP}px; display: flex; justify-content: center; }}
#{ID}-card {{
  display: flex; flex-direction: column; align-items: center; padding: 26px 56px 30px;
  border-radius: 34px; background: {CARD}; box-shadow: 0 18px 50px rgba(0,0,0,0.45);
  border: 2px solid rgba(255,182,39,0.55);
}}
#{ID}-label {{ font-family: "{FONT}", sans-serif; font-weight: 700; font-size: 32px; letter-spacing: 0.16em;
  text-transform: uppercase; color: rgba(255,255,255,0.85); }}
#{ID}-row {{ display: flex; align-items: baseline; gap: 14px; margin-top: 6px; }}
#{ID}-num {{ font-family: "{FONT}", sans-serif; font-weight: 900; font-size: 140px; line-height: 1; color: {ACCENT};
  font-variant-numeric: tabular-nums; text-shadow: 0 0 40px rgba(255,182,39,0.45); }}
#{ID}-unit {{ font-family: "{FONT}", sans-serif; font-weight: 900; font-size: 72px; color: #fff; }}
</style>
<div id="root" data-composition-id="{ID}" data-width="{W}" data-height="{H}">
  <div id="{ID}-wrap">
    <div id="{ID}-card">
      <div id="{ID}-label">{LABEL}</div>
      <div id="{ID}-row"><div id="{ID}-num">{VALUE}</div><div id="{ID}-unit">{UNIT}</div></div>
    </div>
  </div>
</div>
<script>
(function () {{
  const tl = gsap.timeline({{ paused: true }});
  const num = document.getElementById("{ID}-num");
  const c = {{ v: 0 }};
  tl.fromTo("#{ID}-card", {{ opacity: 0, scale: 0.6, y: -30 }}, {{ opacity: 1, scale: 1, y: 0, duration: 0.45, ease: "back.out(1.7)" }}, 0);
  tl.fromTo(c, {{ v: 0 }}, {{ v: {VALUE}, duration: 0.7, ease: "power3.out",
    onUpdate: () => (num.textContent = Math.round(c.v)) }}, 0.1);
  tl.fromTo("#{ID}-num", {{ scale: 1 }}, {{ scale: 1.12, duration: 0.12, yoyo: true, repeat: 1, ease: "power2.out" }}, 0.8);
  tl.to("#{ID}-card", {{ opacity: 0, scale: 0.9, duration: 0.30, ease: "power2.in" }}, {DUR} - 0.32);
  window.__timelines["{ID}"] = tl;
}})();
</script>
</template>
"""


def build(stem, preset_name):
    presets = json.loads((ROOT / "scripts/graphics_presets.json").read_text(encoding="utf-8"))
    p = presets["presets"][preset_name or presets["default"]]
    tl = json.loads((ROOT / f"out/{stem}.timeline.json").read_text(encoding="utf-8"))
    fps = tl["fps"]
    dur = round(tl["frames"] / fps, 3)
    words = map_to_timeline(load_words(ROOT / f"transcript/{stem}.words.json"), tl)
    proj = ROOT / f"out/graphics/{stem}"
    if (proj / "compositions").exists():
        shutil.rmtree(proj / "compositions")
    (proj / "compositions").mkdir(parents=True, exist_ok=True)
    (proj / "words.timeline.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
    (proj / "hyperframes.json").write_text(json.dumps({
        "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
        "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
        "media": {"autoProxy": True}, "authoringSkill": "hyperframes"}, indent=2), encoding="utf-8")
    (proj / "meta.json").write_text(json.dumps({"id": stem, "name": f"{stem} graphics"}, indent=2), encoding="utf-8")

    W, H = p["width"], p["height"]
    up = (lambda s: s.upper()) if p["uppercase"] else (lambda s: s)
    # captions
    groups = group_words(words, p["max_words"])
    data, markup = [], []
    for gi, g in enumerate(groups):
        ws = [words[i] for i in g]
        start = ws[0]["start"]
        nxt = words[groups[gi + 1][0]]["start"] if gi + 1 < len(groups) else dur
        end = round(min(ws[-1]["end"] + p["group_tail"], nxt, dur), 3)
        texts = [up(w["text"].strip(" ,;:")) for w in ws]
        data.append({"start": start, "end": end, "text": " ".join(texts),
                     "words": [{"start": w["start"]} for w in ws]})
        spans = "".join(f'<span class="cap-word" id="cap-{gi}-{wi}"><span class="cap-bg"></span>'
                        f'<span class="cap-txt">{html.escape(t)}</span></span>' for wi, t in enumerate(texts))
        markup.append(f'  <div class="cap-group" id="cap-{gi}">{spans}</div>')
    (proj / "compositions/captions.html").write_text(CAPTIONS.format(
        W=W, H=H, BOTTOM=p["caption_bottom"], PADX=(W - p["max_text_width"]) // 2, FONT=p["font"],
        WEIGHT=p["weight"], UPPER="text-transform: uppercase;" if p["uppercase"] else "", TEXT=p["text_color"],
        ACCENT=p["accent"], ACCENT_TEXT=p["accent_text"], GROUPS="\n".join(markup),
        DATA=json.dumps(data, ensure_ascii=False), MAXW=p["max_text_width"], FS=p["font_size"],
        MINFS=p["min_font_size"]), encoding="utf-8")
    hosts = [f'<div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" '
             f'data-start="0" data-duration="{dur}" data-track-index="1" data-track-kind="captions" '
             f'data-width="{W}" data-height="{H}" style="z-index: 2"></div>']

    # callouts
    cpath = ROOT / f"out/graphics/{stem}.callouts.json"
    callouts = json.loads(cpath.read_text(encoding="utf-8")) if cpath.exists() else []
    placed = []
    for ci, c in enumerate(callouts):
        cid = f"callout{ci + 1}"
        w = find_word(words, c["at"], c.get("nth", 1))
        start = round(max(0.0, w["start"] - p["callout_lead"] + c.get("offset", 0.0)), 3)
        cdur = round(min(c.get("dur", 2.4), dur - start), 3)
        common = dict(ID=cid, W=W, H=H, TOP=p["callout_top"], CARD=p["card_bg"], ACCENT=p["accent"],
                      FONT=p["font"], WEIGHT=p["weight"], DUR=cdur, LABEL=html.escape(c.get("label", "")))
        if c["kind"] == "tag":
            src = TAG.format(TEXT=html.escape(c["text"]), **common)
        elif c["kind"] == "stat":
            src = STAT.format(VALUE=int(c["value"]), UNIT=html.escape(c.get("unit", "")), **common)
        else:
            raise SystemExit(f"unknown callout kind {c['kind']!r}")
        (proj / f"compositions/{cid}.html").write_text(src, encoding="utf-8")
        hosts.append(f'<div id="{cid}" data-composition-id="{cid}" data-composition-src="compositions/{cid}.html" '
                     f'data-start="{start}" data-duration="{cdur}" data-track-index="2" data-track-kind="graphics" '
                     f'data-width="{W}" data-height="{H}" style="z-index: 3"></div>')
        placed.append((cid, c["kind"], c.get("text") or c.get("value"), start, cdur))
    (proj / "index.html").write_text(HEAD.format(W=W, H=H, DUR=dur, FPS=int(round(fps)), HOSTS="\n".join(hosts)),
                                     encoding="utf-8")
    print(f"project   {proj.relative_to(ROOT).as_posix()}  {W}x{H} {fps:g} fps  {dur}s")
    print(f"words     {len(words)} on the cut, {len(groups)} caption groups")
    for c in placed:
        print(f"callout   {c[0]} {c[1]} {c[2]!s:24} at {c[3]:.2f}s for {c[4]:.2f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("stem")
    b.add_argument("--preset")
    a = ap.parse_args()
    build(a.stem, a.preset)
