---
name: edit-video
description: Edit a raw clip end to end, from raw footage to upload-ready files - intake, AI rough cut with a proof gate, color grade, graphics + captions with a QA gate, voice cleanup, levels, SFX, music, review, export. Runs the other v-ops skills in order, keeps a resumable ledger and stops only at the user's checkpoints. Use when the user hands over raw footage and says "edit this video", "edita esse vídeo", "do the whole thing", "end to end", or asks where an edit stands or to continue one.
---

# Edit video: the whole pipeline, step by step

This skill is the conductor. Every step's how-to lives in its own skill. This one says **which step runs next, what
must pass before moving on, and where to stop for the user**. Run from the repo root in Git Bash after
`source scripts/env.sh`. `STEM` is the clip's file stem. Nothing produced here is committed.

```
SOURCE ─ 01 Intake ─ 02 AI cut ─◆ proof ─ 03 Grade ─ 04a Plan ─ 04b Build ─◆ QA gate (04c) ─┐
                                          (camera only)            ▲    defects → fix ────┘ │
  ┌────────────────────────────────────────────────────────────────────────────────────────┘
  └ 05 [Voice cleanup, opt-in] ─ Levels ─ SFX ─ Music ─ 06 Review (you) ─ 07 Export ─ Final (+ Downloads)
```

Two reads before any step:
- **READ 1, the look (what):** the taste sections of `CLAUDE.md` (editing, audio, color, graphics, sound, music,
  export) and the presets in `scripts/*_presets.json` and `graphics-styles/`. They are the same in every app.
- **READ 2, the app playbook (how):** the "Editor app" section of `CLAUDE.md` plus each step's skill. The
  only playbook built is **DaVinci Resolve**. If the user wants Premiere, CapCut, Final Cut or no app, say that
  playbook doesn't exist yet and ask: the editor choice is one of the things to ask about.

## The ledger: `scripts/pipeline.py`
Every run keeps `out/STEM/STEM.pipeline.json`. Its `status` command always names the **NEXT** step and the skill
section that does it, so an edit can be resumed in any later session.
```bash
"$WHISPERX_PY" scripts/pipeline.py init STEM --format reels --source camera [--straight] [--cleanup offer]
"$WHISPERX_PY" scripts/pipeline.py status STEM
"$WHISPERX_PY" scripts/pipeline.py mark STEM <step> pass|fail|skip --note "the numbers that prove it"
"$WHISPERX_PY" scripts/pipeline.py gate STEM graphics|final       # automated gates, they mark themselves
"$WHISPERX_PY" scripts/pipeline.py reopen STEM <step> --note why  # this step and all later ones run again
```
Rules: **mark a step `pass` only after its own verify passed**, with the key numbers in `--note`. A step can't
pass while an earlier one is pending. When `status` prints **STOP** (a step failed twice), stop and tell the user
what failed, with the output. Don't try a third time.

## Start: classify, then go
On "edit this video" with a file: `ls raw/` and the ledger first (`status STEM`). If a ledger exists, resume at
NEXT and don't start over. Otherwise, decide these from the user's words and `ffprobe`, say them in one line,
and start (don't ask):
| decision | how | default |
|---|---|---|
| `--format` | `reels`: vertical talking head, short. `explainer`: a second voice (phone / speaker). `long-form`: horizontal or longer than ~3 min. `raw`: user asks for a lo-fi / native TikTok look | `reels` |
| `--source` | `screen` for a screen recording (no camera, screen-sized frame), else `camera` | `camera` |
| `--straight` | the user said to put it straight on the timeline, or "don't ask, just do it" | off |
| `--cleanup` | `yes` if they mention noise, buzz or echo; `no` if they decline; else `offer` | `offer` |
`init` sets the presets per format (shown in `status`) and pre-skips the grade for `screen` and `raw` sources,
as the diagram says. Use the presets it prints for every step below.

The timeline is `STEM rough cut`. If that name is taken (the clip was edited before), this run is
`STEM rough cut v2` (v3...) and writes its files beside the old ones (see "Keep the run safe"). A new clip in a
different frame rate than the `v-ops` project needs its own named project (rough-cut §1). Start each new video in a
fresh chat: the ledger carries the state, so a chat never needs another video's history.

## Adopt a project already started
When the user points at a Resolve project and timeline they already worked on ("finish this one", "add captions
and sound to my timeline in X"):
1. **Only the project they named, with their yes.** Projects holding other work are off limits otherwise
   (CLAUDE.md). Load it, then `DuplicateTimeline` their timeline as `<their name> v-ops` and work only on the copy:
   theirs stays untouched as the fallback.
2. **Read what's there** (`GetItemListInTrack` on every track, track names, the color nodes): which steps they
   already did. Say it in one line: "cut done by hand, no grade, no captions, music on A3 ...".
3. **Pick the first step to run** and init with it: `pipeline.py init STEM --adopt "Project/Timeline v-ops"
   --from <step>`. Earlier steps are skipped as "adopted"; their cut is never re-cut and never proof-gated.
   STEM is the stem of the source clip on V1.
4. **Fill the inputs the later steps need**: copy the V1 source clip into `raw/` and transcribe it (the graphics
   map its words through V1). Captions need **one source clip on V1**; a timeline cut from several clips gets
   callouts and sound, not captions, until graphics.py maps more than one source. Say so up front.
5. **Don't stack on their work**: if they already have a music bed, their own titles or a grade, ask whether to
   keep theirs (skip that step) or replace it. New tracks keep v-ops names (`Graphics`, `SFX`, `Music`).
Then run the steps from `status` NEXT as usual. Checkpoint 2 (review) and the go to export still apply.

## The steps
Each row: what to run, then the check that must hold before `mark ... pass`.

**01 intake**, rough-cut §1. Copy into `raw/` (never move), `ffprobe`. Pass: the file is in `raw/`, and you have
its size, rate and duration. Footage at a rate other than the `v-ops` project's timeline needs a new named project.

**02 cut**, rough-cut §2-4. Transcribe, propose, edit as an editor (retakes, off-script), build in Resolve on
the `v-ops` project as `STEM rough cut`.
→ **Checkpoint 1** (skip it with `--straight`): show the kept/dropped list and, if `--cleanup offer`, offer the
voice cleanup in the same message ("clean buzz, rumble and echo first? recommended for camera audio"). Wait for
both answers, then build. With `--straight`, build first, run the cleanup (the audio taste says clean first), and
show the list afterwards.

**02 proof gate**, rough-cut §5. Every value `True` on V1 and A1 (count, src, lengths, contiguous, total). Mark
`proof` with the piece count and the cut length against the raw length.

**03 grade**, color-grade §0-3 with the format's color preset. Pass: LUT on the `v-ops look` Post-Clip node, all
V1 clips assigned, the render matches the LUT math (~1-2/255 mean). Skipped for `screen` / `raw`.

**04a plan**, graphics-captions §1-2. Read the live timeline back (`out/STEM/STEM.timeline.json`), then write the
callouts. Also **storyboard every beat** in `out/STEM/STEM.storyboard.md`: one row per beat (timeline time,
what is said, what is on screen: caption group / name tag / stat card / nothing, and why). Every stat must be a
number actually said. Pass: callouts.json and storyboard written. Show the storyboard in your progress message,
but only wait on it at checkpoint 1 when it was part of that message.

**04b build**, graphics-captions §3-4. Build with the format's style, lint, `check --json > ../STEM.check.json`,
snapshot, render the ProRes 4444 `.mov`, lay it on V2 `Graphics`. Pass: it's on the timeline.

**04c QA gate**: `pipeline.py gate STEM graphics` (check ok, ProRes with alpha, overlay frames = timeline frames,
overlay newer than the timeline dump and the callouts, every event inside the timeline, no two callouts at once,
captions present) **and** `get_image` from the timeline at each callout's middle and at two caption groups: no
clipped or off-safe text, no black fringe, words in sync with the speech. A visual defect means
`mark graphics-gate fail --note what`. **Defects → fix → re-check:** fix the style or `callouts.json` (never the
generated HTML), redo 04b, run the gate again. The same defect twice = STOP.

**05 cleanup** (opt-in), audio-enhance §1-3. Only when the user said yes (or `--straight` / `--cleanup yes`),
otherwise `mark cleanup skip`. Pass: `ok`, `edit_same`, `frames_same` true, speech level within ~0.5 dB, and the
noise floor down.

**05 levels**, audio-polish §1-5 with the format's audio preset. Pass: the `STEM.polish-check.mov` render lands
within ±0.2 LU of the target (report the peaks and overshoots as the skill says).

**05 sfx**, sound-design §1-4 with the sfx preset, cued to `events.json` from 04b. Pass: `worst_sync_ms` 0, levels
within ~0.2 dB of the plan, voice residual silent, mix peak not above the voice's.

**05 music**, background-music §1-6 with the music preset. Pass: `music_lufs` within 0.2 LU, `sync_ms` 0, peak
unchanged; a licence file with credit lines in `out/music/`. If the video is sponsored or for a brand, say so
before picking a track.

→ **06 review, Checkpoint 2 (always):** stop. Tell the user that timeline `STEM rough cut` is ready in Resolve,
and give one short report: cut length vs raw, pieces kept/dropped, the grade, the callouts, loudness/peak, the
SFX count, the music track and its credit lines, and anything still provisional per CLAUDE.md (the taste sections
marked "review on the first real video"). Ask for **go**, the **title**, and whether they want `--4k` / an `--ad`
cut. The answer is one of three:
- **Go** → mark `review pass` and export. Go without a title: name the files after the video's subject (from the
  transcript) and say they can rename them. Don't stop again to ask.
- **They trimmed by hand** → rough-cut §6 (measure the trims against the proposal), then
  `pipeline.py reopen STEM graphics-plan` and run again from there (graphics, levels, sfx and music all read the
  live timeline; the grade only needs its group re-applied to new clips). Then **Learn** (below), and review again.
- **Notes** ("captions smaller", "music too loud") → fix this video, `reopen` the earliest step the fix touches,
  run again from there, then **Learn**, and review again.

## Learn: feedback becomes taste only with the user's yes
After any trims or notes, sort each change:
- **One-off** (this video's content: a word to keep, one callout moved) → stays in this timeline. Nothing else changes.
- **A rule** (it would apply to the next video too) → propose it in one line each: the file, the setting, old → new,
  and why (for trims: the measured offset, e.g. "tails +2 frames on 14 of 18 cuts"). Ask **"make this the
  default?"** in the same message as the review question, so it costs no extra stop.
On yes: change the preset / style / script default (`scripts/*_presets.json`, `graphics-styles/`, the defaults at
the top of a script), update the matching "My ... taste" section of `CLAUDE.md` (and drop its "provisional" line
if this settles it), and offer to commit. Never write notes about one clip into the repo. On no, change nothing.
Provisional taste items (CLAUDE.md) get raised the same way on the first real video.

**07 export**, export-video §1. Render the ProRes master (and the ad master with `--ad`). Pass: `JobStatus`
complete, no `disabled_tracks` (or the user said that's fine).

**final**, export-video §2 (`export.py` with the title), then `pipeline.py gate STEM final`: every file passes
its checks, it's in Downloads, and the report is newer than the master. Report each file's name, size, bitrate,
LUFS, peak, and the music credit lines for the description.

## Keep the run safe
- Before every Resolve step, check that the project is `v-ops` (or the clip's own named project) and the current
  timeline is `STEM rough cut`. Set it by name if not. Never touch another project's timelines.
- One clip per ledger. One timeline per clip: re-runs update it in place (the skills clear and re-lay their
  own tracks). Don't create `v2` timelines unless the cut itself is rebuilt.
- **Every file of a run lives in `out/STEM/`** (layout in `scripts/paths.py`): the ledger, timeline dumps, WAVs,
  overlays, check renders (`TargetDir out\STEM`), `graphics/` (the HyperFrames project) and `export/`. Only the
  SFX pack (`out/sfx/`) and downloaded music with its licences (`out/music/`) are shared between videos.
- **Resolve locks files its timelines use** (Windows): a re-run can't overwrite `STEM.graphics.mov`,
  `STEM.enhanced.mov` or `STEM.music.wav` while a timeline uses them. The scripts (and `paths.py free` for the
  graphics render) then write `-v2`, `-v3`... beside them; import the file they report. Resolve opens media
  lazily, so a write can still fail with EPERM: then pass the `-v2` path by hand (`-o`, `--out`). The gate takes
  the newest `STEM.graphics*.mov`. Never delete old pool clips to free a file: that empties the old timeline.
- Long jobs (transcribe for long clips, renders, export) run in the background or with a big `timeout`.
- Keep the user posted with one line per step (step, the key number, next). Ask nothing beyond the two
  checkpoints, installer popups and clicks in Resolve.

## Not built yet (from the diagram)
- **Other app playbooks** (Premiere, CapCut, Final Cut, "no app"): only Resolve exists.
- **Clipper** (second entry: long-form → 9:16 clips that re-enter at 01). It needs a reframe step: the export
  taste forbids cropping silently. Until it exists, cut the chosen segment as a new clip and run it as a new
  `reels` job only if the footage is already vertical. Otherwise tell the user.
