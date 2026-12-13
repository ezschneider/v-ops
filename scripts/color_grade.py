"""Build the look LUTs for the color-grade skill.

Each look is a function on display-referred Rec.709 Gamma 2.4 RGB in [0, 1] (what a node is handed in a
non-color-managed DaVinci YRGB project). A preset bakes a look at an intensity and a saturation into one
.cube, because Resolve's scripting API can set a node's LUT but not its key gain or saturation.

  "$WHISPERX_PY" scripts/color_grade.py build [--preset autumn]   # writes the .cube files, prints SetLUT path
  "$WHISPERX_PY" scripts/color_grade.py list                      # looks and presets
  "$WHISPERX_PY" scripts/color_grade.py preview IN.png OUT.png [--preset autumn]  # apply a preset to a still
  "$WHISPERX_PY" scripts/color_grade.py import FILE.cube --name NAME [--intensity 0.8 --saturation 1.2] [--default]
      # copy an outside 3D .cube into the LUT folder (v-ops/imported/) and add a preset that uses it

intensity 0.8 = the look mixed 80 % over the original (like a node's Key Output Gain 0.8).
saturation 1.2 = chroma x1.2 around Rec.709 luma, applied after the look (Resolve Sat 50 -> 60).
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PRESETS = HERE / "color_presets.json"
LUT_ROOT = Path(r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT")
LUT_SUBDIR = "v-ops"  # Resolve shows it as a folder in the LUT browser
LUMA = np.array([0.2126, 0.7152, 0.0722])


# ---------- helpers (vectorised, x has shape (..., 3)) ----------
def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def rgb_to_hsv(x):
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    mx, mn = x.max(-1), x.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-9
    rc = np.where(nz, (mx - r) / np.where(nz, d, 1), 0)
    gc = np.where(nz, (mx - g) / np.where(nz, d, 1), 0)
    bc = np.where(nz, (mx - b) / np.where(nz, d, 1), 0)
    h = np.where(r == mx, bc - gc, np.where(g == mx, 2.0 + rc - bc, 4.0 + gc - rc))
    h = np.where(nz, (h / 6.0) % 1.0, 0.0)
    s = np.where(mx > 1e-9, d / np.where(mx > 1e-9, mx, 1), 0.0)
    return h * 360.0, s, mx


def hsv_to_rgb(h, s, v):
    h = (h % 360.0) / 60.0
    i = np.floor(h).astype(int) % 6
    f = h - np.floor(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    out = np.select(
        [i[..., None] == k for k in range(6)],
        [np.stack(c, -1) for c in ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))],
    )
    return out


def hue_window(h, center, width):
    """1 at center, smooth falloff to 0 at +-width (degrees, wraps)."""
    d = np.abs(((h - center + 180.0) % 360.0) - 180.0)
    return 1.0 - smoothstep(0.0, width, d)


def saturate(x, amount):
    y = (x * LUMA).sum(-1, keepdims=True)
    return y + (x - y) * amount


# ---------- looks ----------
def look_autumn_rec709(x):
    """Autumn: warm amber balance, greens turned toward golden olive, blues pulled to a muted teal,
    soft filmic contrast with brown-lifted blacks and creamy highlights. Skin hues (~10-45 deg) are kept."""
    # 1. hue work in HSV
    h, s, v = rgb_to_hsv(x)
    g = hue_window(h, 115.0, 60.0)  # greens / yellow-greens
    h = h - 50.0 * g * smoothstep(0.0, 0.15, s)  # 115 -> ~65 (olive gold); grey stays grey
    s = s * (1.0 - 0.12 * g)
    c = hue_window(h, 215.0, 45.0)  # cyan / blue
    h = h - 12.0 * c
    s = s * (1.0 - 0.22 * c)
    o = hue_window(h, 32.0, 22.0) * (1.0 - hue_window(h, 22.0, 10.0))  # orange, not the skin core
    s = s * (1.0 + 0.10 * o)
    x = hsv_to_rgb(h, np.clip(s, 0, 1), v)

    # 2. warm white balance (gamma-space gains, normalised so mid grey keeps its luma)
    x = x * np.array([1.045, 1.0, 0.90])
    x = x / (np.array([1.045, 1.0, 0.90]) @ LUMA)

    # 3. soft S-curve per channel around 0.42, then lift blacks and roll off whites
    pivot, k = 0.42, 1.18
    x = np.clip(x, 0, None)
    lo = pivot * (x / pivot) ** k
    hi = 1 - (1 - pivot) * np.clip((1 - x) / (1 - pivot), 0, None) ** k
    x = np.where(x < pivot, lo, hi)
    x = 0.035 + x * (0.975 - 0.035)

    # 4. split tone: brown shadows, golden highlights
    y = (x * LUMA).sum(-1, keepdims=True)
    sh = 1.0 - smoothstep(0.0, 0.45, y)
    hl = smoothstep(0.55, 1.0, y)
    x = x + sh * np.array([0.018, 0.006, -0.012]) + hl * np.array([0.012, 0.004, -0.030])
    return x


LOOKS = {"Autumn-Rec709": look_autumn_rec709}


# ---------- outside .cube LUTs ----------
def read_cube(path):
    """Parse a 3D .cube (Resolve / Adobe format). Returns (size, table[b, g, r, 3], dmin, dmax)."""
    size, dmin, dmax, rows = None, np.zeros(3), np.ones(3), []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        t = line.strip()
        if not t or t.startswith("#") or t.startswith("TITLE"):
            continue
        k = t.split()
        if k[0] == "LUT_1D_SIZE":
            raise SystemExit(f"{path}: 1D LUT, only 3D .cube LUTs are supported")
        if k[0] == "LUT_3D_SIZE":
            size = int(k[1])
        elif k[0] == "DOMAIN_MIN":
            dmin = np.array(k[1:4], float)
        elif k[0] == "DOMAIN_MAX":
            dmax = np.array(k[1:4], float)
        elif k[0][0] in "0123456789-+.":
            rows.append([float(v) for v in k[:3]])
        # other keywords (LUT_3D_INPUT_RANGE, LUT_IN_VIDEO_RANGE...) are ignored
    if not size or len(rows) != size ** 3:
        raise SystemExit(f"{path}: not a valid 3D .cube (size {size}, {len(rows)} rows)")
    return size, np.array(rows).reshape(size, size, size, 3), dmin, dmax


def cube_function(path):
    """Trilinear lookup into a .cube, the same as Resolve's default (trilinear) interpolation."""
    n, tab, dmin, dmax = read_cube(path)

    def f(x):
        u = np.clip((x - dmin) / (dmax - dmin), 0.0, 1.0) * (n - 1)
        i0 = np.minimum(np.floor(u).astype(int), n - 2)
        w = u - i0
        r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
        wr, wg, wb = w[..., :1], w[..., 1:2], w[..., 2:]
        out = 0.0
        for db in (0, 1):
            for dg in (0, 1):
                for dr in (0, 1):
                    wt = (wr if dr else 1 - wr) * (wg if dg else 1 - wg) * (wb if db else 1 - wb)
                    out = out + wt * tab[b0 + db, g0 + dg, r0 + dr]
        return out

    f.size = n
    return f


def get_look(p):
    if "lut_file" in p:
        return cube_function(LUT_ROOT / p["lut_file"])
    return LOOKS[p["look"]]


def look_name(p):
    return Path(p["lut_file"]).stem if "lut_file" in p else p["look"]


# ---------- presets / LUT IO ----------
def load_presets():
    return json.loads(PRESETS.read_text(encoding="utf-8"))


def preset_transform(p):
    look = get_look(p)
    k, sat = float(p.get("intensity", 1.0)), float(p.get("saturation", 1.0))

    def f(x):
        y = x + (look(x) - x) * k
        return np.clip(saturate(y, sat), 0.0, 1.0)

    return f


def lut_name(p):
    k, sat = float(p.get("intensity", 1.0)), float(p.get("saturation", 1.0))
    if k == 1.0 and sat == 1.0:
        return look_name(p)
    return f"{look_name(p)} i{round(k * 100)} s{round(sat * 100)}"


def write_cube(path, fn, size, title):
    a = np.linspace(0.0, 1.0, size)
    # .cube order: red changes fastest, then green, then blue
    b, g, r = np.meshgrid(a, a, a, indexing="ij")
    grid = np.stack([r, g, b], -1).reshape(-1, 3)
    out = np.clip(fn(grid), 0.0, 1.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(f'TITLE "{title}"\n# v-ops color_grade.py, input Rec.709 Gamma 2.4\n')
        fh.write(f"LUT_3D_SIZE {size}\nDOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n")
        np.savetxt(fh, out, fmt="%.6f")


def cmd_build(args):
    cfg = load_presets()
    name = args.preset or cfg["default"]
    p = cfg["presets"][name]
    size = int(cfg.get("lut_size", 33))
    paths = {}
    if "lut_file" in p:  # outside LUT: it is its own full-strength look; bake at least its own resolution
        size = max(size, get_look(p).size)
        paths["look"] = p["lut_file"]
        specs = [("preset", p)] if lut_name(p) != look_name(p) else []
        if not specs:
            paths["preset"] = p["lut_file"]
    else:
        specs = [("look", {"look": p["look"]}), ("preset", p)]
    for kind, spec in specs:
        n = lut_name(spec)
        dst = LUT_ROOT / LUT_SUBDIR / f"{n}.cube"
        write_cube(dst, preset_transform(spec), size, n)
        paths[kind] = f"{LUT_SUBDIR}/{n}.cube"
    print(json.dumps({"preset": name, "group": cfg["group_name"], "lut_dir": str(LUT_ROOT),
                      "set_lut": paths["preset"], "full_strength_look": paths["look"],
                      "intensity": p.get("intensity", 1.0), "saturation": p.get("saturation", 1.0)}, indent=1))


def cmd_list(_):
    cfg = load_presets()
    print("looks:", ", ".join(LOOKS))
    for n, p in cfg["presets"].items():
        star = " (default)" if n == cfg["default"] else ""
        print(f"  {n}{star}: {lut_name(p)} - {p.get('about', '')}")


def cmd_import(args):
    src = Path(args.file)
    read_cube(src)  # validate before copying
    dst = LUT_ROOT / LUT_SUBDIR / "imported" / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    cfg = load_presets()
    cfg["presets"][args.name] = {
        "about": args.about or f"Imported LUT {src.name}. Expects {args.expects} input.",
        "lut_file": f"{LUT_SUBDIR}/imported/{src.name}",
        "expects": args.expects,
        "intensity": args.intensity,
        "saturation": args.saturation,
    }
    if args.default:
        cfg["default"] = args.name
    PRESETS.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"preset": args.name, "lut_file": str(dst), "default": cfg["default"]}, indent=1))


def cmd_preview(args):
    from PIL import Image  # only needed here

    cfg = load_presets()
    p = cfg["presets"][args.preset or cfg["default"]]
    img = np.asarray(Image.open(args.inp).convert("RGB"), dtype=np.float64) / 255.0
    out = preset_transform(p)(img)
    Image.fromarray((out * 255 + 0.5).astype(np.uint8)).save(args.out)
    print(args.out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("--preset"); b.set_defaults(fn=cmd_build)
    l = sub.add_parser("list"); l.set_defaults(fn=cmd_list)
    v = sub.add_parser("preview"); v.add_argument("inp"); v.add_argument("out"); v.add_argument("--preset")
    v.set_defaults(fn=cmd_preview)
    i = sub.add_parser("import"); i.add_argument("file"); i.add_argument("--name", required=True)
    i.add_argument("--intensity", type=float, default=1.0); i.add_argument("--saturation", type=float, default=1.0)
    i.add_argument("--expects", default="Rec.709 Gamma 2.4", help="input the LUT was made for (from its docs)")
    i.add_argument("--about"); i.add_argument("--default", action="store_true"); i.set_defaults(fn=cmd_import)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
