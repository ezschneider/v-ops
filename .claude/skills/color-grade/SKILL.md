---
name: color-grade
description: Put the user's look on a cut in DaVinci Resolve - a LUT on the Post-Clip node of a color group that every clip joins, so one node grades the whole video and stays editable. Default look Autumn-Rec709 at 80 % intensity, 120 % saturation; named presets in scripts/color_presets.json. Use when the user asks for color, a grade, a look, a LUT, "make it warm/autumn/cinematic", or to "do the color" on a timeline, usually right after the cut (edit-video step 2).
---

# Color grade: one look LUT on a color group

The chain is: **clip grade (left free for per-shot fixes) → color group Post-Clip node with the look LUT → output**.
Every clip on the timeline joins one color group (`group_name` in the presets, `v-ops look`), so the look lives
on ONE node for the whole video, and the user can still fix any single shot in its own clip grade first.
Run from the repo root in Git Bash after `source scripts/env.sh`. Nothing produced here is committed.

## How the look is made (no LUT files needed from anywhere)
The looks are code in `scripts/color_grade.py`: a function on Rec.709 Gamma 2.4 RGB. `build` evaluates it on a
33³ lattice and writes `.cube` files into Resolve's LUT folder under `v-ops/`
(`C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT\v-ops`). Rebuild any time: same code, same LUT.
**Intensity and saturation are baked into the preset's LUT**, because the scripting API can set a node's LUT
but not its Key Output Gain or Saturation. The full-strength look is written too, for hand use.

| preset | LUT | intensity | saturation | about |
|---|---|---|---|---|
| `autumn` (default) | `v-ops/Autumn-Rec709 i80 s120.cube` | 80 % | 120 % | warm amber, golden-olive greens, muted teal blues, soft contrast, brown blacks; skin hues kept |

Intensity 80 = the look mixed 80 % over the original. Saturation 120 = chroma x1.2 around Rec.709 luma, after
the look (Resolve's Sat 50 → 60). To change taste, tune the preset (or add a preset / a new look function),
rebuild, re-apply. Never hand-edit a .cube.

## Using an outside LUT (bought, downloaded, from a colorist)
Any 3D `.cube` works (other formats: convert to .cube first; 1D LUTs are refused):
```bash
"$WHISPERX_PY" scripts/color_grade.py import "/path/to/Their LUT.cube" --name teal-orange \
    --intensity 0.8 --saturation 1.2 --expects "Rec.709 Gamma 2.4" [--about "..."] [--default]
```
It validates the file, copies it to the LUT folder's `v-ops/imported/` (the original is left alone), and adds a
preset with `lut_file` instead of `look`. From then on it is a preset like any other: `build --preset teal-orange`
bakes intensity / saturation (at the LUT's own resolution or more), and step 2 applies it. With intensity and
saturation both 1.0 the original file is used as is.
- **The LUT file is never committed** (it may be licensed); only its preset entry is. On another machine, import
  it again.
- **Ask the user or read the LUT's docs for its input.** Creative LUTs are usually made for Rec.709 video;
  many are made for a camera's log (S-Log3, V-Log, Apple Log) and look wrong on iPhone Rec.709 footage. Conversion
  LUTs ("X to Rec709") are not looks. Record the input in `--expects`.
- Preview predicts Resolve exactly for outside LUTs too (trilinear, Resolve's default): tested 2026-12-13 with
  Resolve's built-in Kodak 2383 film LUT imported this way at i80 s120: render vs prediction 2.8/255 mean
  (JPEG noise), channel means identical.

## 0. Check the project's color management
The LUTs expect **Rec.709 Gamma 2.4 display video** in the node: a non-color-managed DaVinci YRGB project
(`colorScienceMode` = `davinciYRGB`, `colorSpaceTimeline` Rec.709). In a color-managed project (RCM/ACES) or with
log / HDR (HLG, Dolby Vision iPhone) footage, the LUT gets other data: stop and tell the user. Don't change
another project's color settings.

## 1. Build the LUTs
```bash
"$WHISPERX_PY" scripts/color_grade.py build --preset autumn   # prints set_lut, group, intensity, saturation
```
`list` shows looks and presets. `preview IN.png OUT.png --preset X` applies a preset to a still, for a look
check without Resolve.

## 2. Apply in Resolve (`run_script`, paste GROUP / LUT / LABEL from step 1)
```python
GROUP = 'v-ops look'
LUT = 'v-ops/Autumn-Rec709 i80 s120.cube'
LABEL = 'autumn i80 s120'
p = project
p.RefreshLUTList()  # Resolve only sees new .cube files after this
tl = p.GetCurrentTimeline()
g = next((x for x in (p.GetColorGroupsList() or []) if x.GetName() == GROUP), None) or p.AddColorGroup(GROUP)
items = [it for t in range(1, tl.GetTrackCount('video') + 1) if tl.GetTrackName('video', t) != 'Graphics'
         for it in (tl.GetItemListInTrack('video', t) or [])]  # never grade the graphics overlay
other = [it.GetName() for it in items if it.GetColorGroup() and it.GetColorGroup().GetName() != GROUP]
assigned = [it.AssignToColorGroup(g) for it in items]
gr = g.GetPostClipNodeGraph()
ok = gr.SetLUT(1, LUT); gr.SetNodeLabel(1, LABEL)
result = {'items': len(items), 'assigned': sum(assigned), 'was_in_other_group': other,
          'lut': gr.GetLUT(1), 'tools': gr.GetToolsInNode(1), 'saved': resolve.GetProjectManager().SaveProject()}
```
- If `was_in_other_group` isn't empty, the user had grouped clips by hand: tell them which were moved.
- Color groups belong to the project, not the timeline: re-running on another timeline of the same project reuses
  the group, so a LUT change there changes every timeline using it. For a one-off look, use another group name.
- New clips added later need step 2 again (they don't join the group by themselves).
- Clip grades are never touched. Switching presets = re-run step 2 with the other LUT (same group, same node).

## 3. Verify frame for frame
Grab the same frame before (when there is no grade yet) and after with `get_image` (source `timeline`,
`frame_offset`), then check Resolve against the LUT math:
```bash
"$WHISPERX_PY" scripts/color_grade.py preview BEFORE.jpg out/STEM/grade-pred.png --preset autumn
```
and compare `out/STEM/grade-pred.png` with the after frame (mean absolute difference should be ~1-2 /255, JPEG noise;
channel means equal). A big gap means the node gets other data (color management, a clip grade, wrong node).
Show the user the before / after frames and report preset, LUT, group, and the clip count.

## Facts learned the hard way
- 21.2.1.7: `AddColorGroup` makes a group whose Post-Clip graph already has 1 node; `SetLUT(1, 'v-ops/x.cube')`
  works with forward slashes (reads back with a backslash) after `RefreshLUTList()`. No page switch needed.
- `Graph` has no saturation, gain or key setters; `SetCDL` exists only on clips (TimelineItem), not group graphs.
- On the first test (2026-12-13, iPhone 720x1280 talking head) the Resolve render matched the Python prediction
  to 1.5/255 mean, channel means identical.

## Status: provisional look, review on the first real video
The Autumn-Rec709 look is an original look written for this repo (the user had no LUTs), tested only on one
test take. On the first real video, show the user before / after and tune `color_grade.py` / the preset
(warmth, green shift, black lift, intensity, saturation) with them. Write what they settle on into the presets
and "My color taste" in CLAUDE.md as general rules, and update or remove this section.
