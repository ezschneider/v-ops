# Graphics styles

Each folder is one look for captions and callouts, used by `scripts/graphics.py build <stem> --style <name>`
(no `--style` = the `default` in `index.json`). `graphics.py styles` lists them.

```
graphics-styles/
  index.json          default style + one line per style
  _base/              shared HyperFrames templates (not a style by itself)
    index.html          root composition (mounts captions + callouts)
    captions.html       word-synced caption groups
    tag.html            name tag callout   ("kind": "tag")
    stat.html           count-up stat card ("kind": "stat")
  reels/style.json    the default vertical-reels look
```

## style.json
- `extends`: the style whose templates (and values) it starts from, usually `_base`. A style can extend
  another style, e.g. `"extends": "reels"` to change only a colour.
- `canvas`: `width`, `height` of the overlay (Resolve scales it to the timeline).
- `grouping`: `max_words` per caption group, `break_gap` (s, a pause that starts a new group),
  `group_tail` (s a group stays after its last word), `callout_lead` (s a callout starts before its word).
- `tokens`: every value the templates use as `{{token}}` (font, sizes, colours, positions). A missing token
  stops the build and names it.

## Making a new style
1. Copy `reels/` to a new folder, change `name`, `about` and the tokens. Add it to `index.json`.
2. For a different animation or layout, put your own `captions.html` / `tag.html` / `stat.html` in the style's
   folder; it replaces the base one for that style only. A new callout kind = a new `<kind>.html`.
3. Build, `lint`, `check`, `snapshot` (see the graphics-captions skill), and look at it before using it.

Templates follow the HyperFrames contract (`/hyperframes` skill): everything inside `<template>`, one paused
GSAP timeline registered as `window.__timelines["<id>"]`, no randomness or timers. Values the generator always
provides: `width`, `height`, `pad_x`, `uppercase_css`; captions: `groups`, `data`; callouts: `id`,
`duration`, `label`, `text`, `value`, `unit`; root: `fps`, `hosts`.
