"""Where a video's files live: one folder per video, named after its clip.

    out/<stem>/                    everything one edit makes (the ledger, timeline dumps, WAVs, overlays, checks)
    out/<stem>/graphics/           the HyperFrames project for the overlay
    out/<stem>/export/             Resolve's ProRes master, the platform files and their reports
    out/sfx/<pack>/                the SFX pack, shared by every video (built from code)
    out/music/                     downloaded music tracks and their licence files, shared by every video
    transcript/<stem>.*.json       words and cut list (kept apart: out/ is disposable, a transcript is not)

    "$WHISPERX_PY" scripts/paths.py free out/IMG_1234/IMG_1234.graphics.mov
prints a path that can be written: the one given, or the next free .graphics-v2.mov... when DaVinci Resolve holds
the file open (Windows locks media that a timeline uses, so a re-run can't overwrite it).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"


def video_dir(stem):
    d = OUT / stem
    d.mkdir(parents=True, exist_ok=True)
    return d


def vfile(stem, suffix):
    """out/<stem>/<stem><suffix>, e.g. vfile("IMG_1234", ".timeline.json")."""
    return video_dir(stem) / f"{stem}{suffix}"


def graphics_dir(stem):
    return video_dir(stem) / "graphics"


def export_dir(stem):
    d = video_dir(stem) / "export"
    d.mkdir(parents=True, exist_ok=True)
    return d


def locked(p):
    """True when another program (Resolve) holds p open so it can't be overwritten: Windows then refuses
    to open it for writing or to rename it. Resolve opens media lazily, so a file can test free and still
    fail later; on EPERM, write -v2 by hand."""
    p = Path(p)
    if not p.exists():
        return False
    tmp = p.with_name(p.name + ".locktest")
    try:
        open(p, "r+b").close()
        p.rename(tmp)
        tmp.rename(p)
        return False
    except OSError:
        return True


def free(p):
    """p itself, or p with -v2, -v3... before its extension (STEM.graphics-v2.mov), whichever isn't locked."""
    p = Path(p)
    if not locked(p):
        return p
    n = 2
    while True:
        q = p.with_name(f"{p.stem}-v{n}{p.suffix}")
        if not locked(q):
            return q
        n += 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "free":
        print(free(sys.argv[2]).as_posix())
    else:
        sys.exit(__doc__)
