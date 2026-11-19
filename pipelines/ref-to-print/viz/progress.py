"""Phone-friendly progress image after a judge run, optionally sent to Telegram.

    python -m viz.progress --job-dir DIR [--label TEXT] [--ref PATH] [--notify]
        [--out-root ~/dsh-work/progress] [--viewer-url URL]

Reads DIR/reports/trial.json (checks.blender_trial) and bumps the counter DIR/reports/progress.n.
Builds one 1080 px wide PNG: header (label, iteration, PASS/FAIL, one line per stage, up to 3
failures), the silhouette overlay (grey overlap, blue reference only, orange render only, same
normalisation and mirror choice as viz.compare) and a shaded render. Writes it to
<out-root>/<label-or-job>/iter-NN.png and prints the path. --ref defaults to the trial's ref.

--notify runs `dsh-notify --photo PATH --caption TEXT` (env R2P_NOTIFY_CMD replaces the command,
split like a shell line, for tests). A notify failure only prints a warning.

Exit 0 whenever the sheet was written, 2 for bad input (no or unreadable trial.json).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from viz import compare, render

WIDTH = 1080
PAD = 20
PANEL = (WIDTH - 3 * PAD) // 2
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
NOTIFY_CMD = "/home/atom/dev/dsh/bin/dsh-notify"
BG, FG, BAD, GOOD = (250, 250, 250), (30, 30, 35), (190, 40, 40), (30, 130, 60)
GREY, BLUE, ORANGE = (170, 170, 175), (50, 110, 220), (240, 140, 30)


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default(size)


def has_glyphs() -> bool:
    return Path(FONT_PATH).is_file()


def next_iteration(reports: Path) -> int:
    counter = reports / "progress.n"
    try:
        n = int(counter.read_text().strip()) + 1
    except (OSError, ValueError):
        n = 1
    counter.write_text(f"{n}\n")
    return n


def overlay(render_path: Path, ref_path: Path) -> tuple[Image.Image, float]:
    """Normalised overlay of render and reference (better of plain/mirrored), plus its IoU."""
    r = compare.normalise(compare.mask_from_image(render_path)[0])
    f_mask = compare.mask_from_image(ref_path)[0]
    plain, flipped = compare.normalise(f_mask), compare.normalise(f_mask[:, ::-1])
    f = flipped if compare.iou(r, flipped) > compare.iou(r, plain) else plain
    rgb = np.full(r.shape + (3,), 255, dtype=np.uint8)
    rgb[f & ~r], rgb[r & ~f], rgb[r & f] = BLUE, ORANGE, GREY
    return Image.fromarray(rgb).resize((PANEL, PANEL), Image.NEAREST), compare.iou(r, f)


def shaded_panel(job_dir: Path) -> Image.Image | None:
    for name in ("three_quarter.png", "side.png"):
        p = job_dir / "views" / "trial" / name
        if p.is_file():
            return Image.open(p).convert("RGB")
    out = job_dir / "views" / "progress"
    try:
        if render.main(["--job-dir", str(job_dir), "--views", "three_quarter,side", "--out-dir", str(out)]) != 0:
            return None
        return Image.open(out / "three_quarter.png").convert("RGB")
    except Exception:
        return None


def build_sheet(doc: dict[str, Any], title: str, n: int, job_dir: Path, ref: Path | None) -> Image.Image:
    big, mid, small, label_font = font(40), font(30), font(24), font(28)
    glyphs = has_glyphs()
    mark = (lambda p: "✓" if p else "✗") if glyphs else (lambda p: "ok" if p else "FAIL")
    verdict = "PASS" if doc.get("passed") else "FAIL"
    lines = [(f"{title} · iter {n} · {verdict}", GOOD if doc.get("passed") else BAD, big)]
    for name, stage in doc.get("stages", {}).items():
        lines.append((f"{name}  {mark(stage.get('passed'))}", GOOD if stage.get("passed") else BAD, mid))
    for failure in doc.get("failures", [])[:3]:
        for i, row in enumerate(textwrap.wrap(failure, 56)[:3]):
            lines.append((("- " if i == 0 else "  ") + row, FG, small))

    value, note = doc.get("iou"), ""
    ov = None
    ref = ref or (job_dir / doc["ref"] if doc.get("ref") else None)
    render_sil = job_dir / "views" / "trial" / f"silhouette_{doc.get('view', 'side')}.png"
    try:
        ov, value = overlay(render_sil, ref)  # type: ignore[arg-type]
    except Exception as exc:
        note = f"no overlay ({str(exc)[:30]})"
    shaded = shaded_panel(job_dir)

    def row_h(f: Any) -> int:
        return int(f.size * 1.4)

    head_h = PAD + sum(row_h(f) for _, _, f in lines) + PAD
    sheet = Image.new("RGB", (WIDTH, head_h + 40 + PANEL + 50), BG)
    d = ImageDraw.Draw(sheet)
    y = PAD
    for text, colour, f in lines:
        d.text((PAD, y), text, fill=colour, font=f)
        y += row_h(f)
    min_iou = doc.get("min_iou", 0.6)
    label_a = f"IoU {value:.2f} (min {min_iou:g})" if value is not None else "IoU not measured"
    d.text((PAD, head_h), label_a, fill=FG, font=label_font)
    d.text((2 * PAD + PANEL, head_h), "render", fill=FG, font=label_font)
    py = head_h + 40
    for x, img, msg in ((PAD, ov, note or "no overlay"), (2 * PAD + PANEL, shaded, "no parts to render")):
        if img is not None:
            sheet.paste(img.resize((PANEL, PANEL), Image.LANCZOS) if img.size != (PANEL, PANEL) else img, (x, py))
        else:
            d.rectangle((x, py, x + PANEL, py + PANEL), outline=GREY, width=2)
            d.text((x + 16, py + PANEL // 2 - 14), msg, fill=FG, font=small)
    d.text((PAD, py + PANEL + 10), "grey overlap, blue ref only, orange render only", fill=FG, font=font(22))
    return sheet


def caption(doc: dict[str, Any], label: str, n: int, viewer_url: str | None) -> str:
    stages = " ".join(f"{k} {'ok' if s.get('passed') else 'FAIL'}" for k, s in doc.get("stages", {}).items())
    iou = doc.get("iou")
    shown = "n/a" if iou is None else f"{iou:.2f}"
    text = f"{label} iter {n}: {'PASS' if doc.get('passed') else 'FAIL'} · IoU {shown} · {stages}"
    return f"{text}\n{viewer_url}" if viewer_url else text


def notify(path: Path, text: str) -> None:
    cmd = shlex.split(os.environ.get("R2P_NOTIFY_CMD") or NOTIFY_CMD)
    try:
        done = subprocess.run([*cmd, "--photo", str(path), "--caption", text], capture_output=True,
                              text=True, timeout=30)
        if done.returncode != 0:
            print(f"warning: notify exited {done.returncode}: {done.stderr.strip()[:200]}", file=sys.stderr)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"warning: notify failed: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="viz.progress", description=__doc__.split("\n")[0])
    ap.add_argument("--job-dir", required=True, type=Path)
    ap.add_argument("--label")
    ap.add_argument("--ref", type=Path)
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--out-root", type=Path, default=Path("~/dsh-work/progress"))
    ap.add_argument("--viewer-url")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    job_dir: Path = args.job_dir
    trial = job_dir / "reports" / "trial.json"
    try:
        doc = json.loads(trial.read_text())
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {trial}: {exc}", file=sys.stderr)
        return 2
    try:
        label = args.label or str(doc.get("job") or job_dir.name)
        n = next_iteration(job_dir / "reports")
        sheet = build_sheet(doc, label, n, job_dir, args.ref)
        out = args.out_root.expanduser() / label / f"iter-{n:02d}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(out)
    if args.notify:
        notify(out, caption(doc, label, n, args.viewer_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
