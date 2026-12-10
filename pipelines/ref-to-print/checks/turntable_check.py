"""Check a looped turntable render made by viz/turntable.py (params schema turntable.params/1).

    uv run python -m checks.turntable_check --job-dir jobs/<job> [--quick] [--out reports/turntable.json]

--quick checks the preview made by `turntable.py --quick` (views/<job>-quick.mp4, views/quick-####.png, half size).

Rules (all read from the job's params.json):
    video.exists      out_video exists and is non-empty
    video.frames      the MP4's video track has motion.frames samples (parsed from the stsz box; no ffprobe needed)
    video.size        the track's width x height equals render.resolution
    loop.seam         check frames 1 and frames+1 differ by at most 1.5 (mean abs diff, 0-255): the loop is seamless
    bg.white          the four corners of check frame 1 are at least 245 in every channel
Exit 0 pass, 1 a rule failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

from checks.report import EXIT_ERROR, finish, make_report, result

SEAM_MAX = 1.5
WHITE_MIN = 245


def _boxes(buf: bytes, start: int, end: int):
    i = start
    while i + 8 <= end:
        size, kind = struct.unpack(">I4s", buf[i:i + 8])
        hdr = 8
        if size == 1:
            size, hdr = struct.unpack(">Q", buf[i + 8:i + 16])[0], 16
        elif size == 0:
            size = end - i
        if size < hdr:
            return
        yield kind.decode("latin-1"), i + hdr, i + size
        i += size


def _find(buf, start, end, path):
    for kind, s, e in _boxes(buf, start, end):
        if kind == path[0]:
            if len(path) == 1:
                return s, e
            hit = _find(buf, s, e, path[1:])
            if hit:
                return hit
    return None


def mp4_video_info(path: Path) -> tuple[int, int, int]:
    """(sample_count, width, height) of the first video track."""
    buf = path.read_bytes()
    moov = _find(buf, 0, len(buf), ["moov"])
    if not moov:
        raise ValueError("no moov box")
    for kind, s, e in _boxes(buf, *moov):
        if kind != "trak":
            continue
        hdlr = _find(buf, s, e, ["mdia", "hdlr"])
        if not hdlr or buf[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
            continue
        tkhd = _find(buf, s, e, ["tkhd"])
        w, h = struct.unpack(">II", buf[tkhd[1] - 8:tkhd[1]])
        stsz = _find(buf, s, e, ["mdia", "minf", "stbl", "stsz"])
        count = struct.unpack(">I", buf[stsz[0] + 8:stsz[0] + 12])[0]
        return count, w >> 16, h >> 16
    raise ValueError("no video track")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job-dir", required=True, type=Path)
    ap.add_argument("--out")
    ap.add_argument("--quick", action="store_true", help="check the --quick preview instead of the final render")
    a = ap.parse_args(argv)
    try:
        P = json.loads((a.job_dir / "params.json").read_text())
        R, M = P["render"], P["motion"]
        if a.quick:  # the names and size turntable.py quick_mode() uses
            R = dict(R, out_video=f"views/{P['job']}-quick.mp4", out_check_prefix="views/quick-",
                     resolution=[v // 2 for v in R["resolution"]])
    except (OSError, KeyError, ValueError) as e:
        print(f"bad input: {e}", file=sys.stderr)
        return EXIT_ERROR
    from PIL import Image, ImageChops, ImageStat

    res: list[dict] = []
    video = a.job_dir / R["out_video"]
    ok = video.is_file() and video.stat().st_size > 0
    res.append(result("video", "video.exists", ok, note=str(video)))
    if ok:
        try:
            n, w, h = mp4_video_info(video)
            res.append(result("video", "video.frames", n == M["frames"], n, M["frames"], "frames"))
            res.append(result("video", "video.size", [w, h] == list(R["resolution"]), w * h,
                              R["resolution"][0] * R["resolution"][1], "px", f"{w}x{h}"))
        except (ValueError, struct.error, TypeError) as e:
            res.append(result("video", "video.frames", False, note=f"unreadable mp4: {e}"))

    pre = str(a.job_dir / R["out_check_prefix"])
    first, last = Path(f"{pre}0001.png"), Path(f"{pre}{M['frames'] + 1:04d}.png")
    if first.is_file() and last.is_file():
        im1, im2 = Image.open(first).convert("RGB"), Image.open(last).convert("RGB")
        diff = sum(ImageStat.Stat(ImageChops.difference(im1, im2)).mean) / 3
        res.append(result("loop", "loop.seam", diff <= SEAM_MAX, diff, SEAM_MAX, "mean abs diff"))
        W, H = im1.size
        corners = [im1.getpixel(p) for p in ((2, 2), (W - 3, 2), (2, H - 3), (W - 3, H - 3))]
        lo = min(min(c) for c in corners)
        res.append(result("background", "bg.white", lo >= WHITE_MIN, lo, WHITE_MIN, "0-255"))
    else:
        res.append(result("loop", "loop.seam", False, note=f"need {first.name} and {last.name}: run --do check"))

    return finish(make_report("gate", res, P.get("job")), a.out)


if __name__ == "__main__":
    sys.exit(main())
