"""Verify ONE part between build steps, inside Blender (bpy only, no trimesh).

The dsh session cannot run the host judge (`checks.blender_trial` needs trimesh, and dsh-staging has no
network to install it). This script runs where Blender runs, on the host, through the plugin's
`blender_run` headless job, or directly:

    blender -b --factory-startup --python checks/blender_part_check.py -- \
        --job-dir jobs/chain-chomp-blender --part eye_left [--spec checks/chomp_part_spec.json]

Through the plugin, with absolute worktree paths. Pass the arguments in `env`, because the plugin drops `args`:

    blender_run(action="submit", kind="headless",
                script_file="<worktree>/pipelines/ref-to-print/checks/blender_part_check.py",
                env={"R2P_PART_ARGS": "--job-dir <worktree>/pipelines/ref-to-print/jobs/chain-chomp-blender --part eye_left"})
    blender_run(action="collect", id=<jobId>)   # read the VERIFY line

What it checks, the same way the host judge does:
  1. build/<part>.blend (round 4) or build/<part>.py exists; build/interface.json is at most 16 KB.
  2. .blend: copied alone into a temp folder with interface.json, then inspected by checks/blend_export.py
     (no linked libraries, exactly one visible mesh CHOMP_<part>, mm units, no code text blocks) and exported
     (modifiers applied). .py: the script builds alone there (`--factory-startup`), 120 s timeout.
  3. The mesh: no non-manifold edges (watertight), outward normals (signed volume > 0), triangles under
     the spec's max, bbox within the spec's tolerance per axis, volume within the spec's tolerance.
  4. If parts/<part>.stl exists: its bbox matches the isolated export within 0.05 mm (G0.modular).
It writes reports/parts/<part>.json and ends with one line `VERIFY <part> PASS` or `VERIFY <part> FAIL`.
It does not check mates (overlaps, clearances, the hinge sweep) or the silhouette: the host judge does.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SPEC = HERE / "chomp_part_spec.json"
INTERFACE_MAX_BYTES = 16_384
MODULAR_TOL_MM = 0.05


def _args(argv: list[str]) -> argparse.Namespace:
    """Arguments: after `--`, else env R2P_PART_ARGS (shell words), else DSH_ARGS if a non-empty JSON array.

    The plugin's blender_run declares `args` as a string, and its job builder keeps only arrays, so
    `args` never arrives (lib/runtime/execution/jobs/script/args.js, 3.1.0-alpha.1). `env` does arrive."""
    import shlex

    tail = argv[argv.index("--") + 1:] if "--" in argv else []
    if os.environ.get("R2P_PART_ARGS", "").strip():  # first: the plugin's wrapper leaves a bare `--` in argv
        argv = shlex.split(os.environ["R2P_PART_ARGS"])
    elif tail:
        argv = tail
    elif os.environ.get("DSH_ARGS", "[]") not in ("", "[]"):
        argv = [str(x) for x in json.loads(os.environ["DSH_ARGS"])]
    else:
        argv = argv[1:]
    p = argparse.ArgumentParser(prog="blender_part_check")
    p.add_argument("--job-dir", required=True, type=Path)
    p.add_argument("--part", required=True)
    p.add_argument("--spec", type=Path, help="default: <job-dir>/../../checks/chomp_part_spec.json")
    p.add_argument("--timeout", type=int, default=120)
    return p.parse_args(argv)


def mesh_stats(stl: Path) -> dict:
    """Load an STL into an empty scene and measure it with bmesh."""
    import bmesh
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.stl_import(filepath=str(stl))
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not objs:
        raise RuntimeError(f"no mesh in {stl}")
    bm = bmesh.new()
    for o in objs:
        tmp = bmesh.new()
        tmp.from_mesh(o.data)
        tmp.transform(o.matrix_world)
        m = bpy.data.meshes.new("t")
        tmp.to_mesh(m)
        tmp.free()
        bm.from_mesh(m)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    xs = [v.co for v in bm.verts]
    lo = [min(c[i] for c in xs) for i in range(3)]
    hi = [max(c[i] for c in xs) for i in range(3)]
    out = {
        "triangles": len(bm.faces),
        "non_manifold_edges": sum(1 for e in bm.edges if not e.is_manifold),
        "volume_mm3": bm.calc_volume(signed=True),
        "bbox_mm": {"min": lo, "max": hi},
    }
    bm.free()
    return out


def run(a: argparse.Namespace) -> int:
    job = a.job_dir.resolve()
    name = a.part
    results: list[dict] = []

    def rule(r: str, ok: bool, note: str, value=None, limit=None) -> None:
        results.append({"rule": r, "passed": bool(ok), "note": note, "value": value, "limit": limit})

    # the plugin runs a temp copy of this script, so find the spec from the job folder, not from __file__
    spec_path = a.spec or job.parent.parent / "checks" / DEFAULT_SPEC.name
    spec = json.loads(spec_path.read_text())
    want = spec["parts"].get(name)
    rule("in_spec", want is not None, f"part {name!r} is in the spec" if want else
         f"part {name!r} is not in the spec; spec parts: {', '.join(spec['parts'])}")
    build = job / "build"
    blend, script, iface = build / f"{name}.blend", build / f"{name}.py", build / "interface.json"
    mode = "blend" if blend.is_file() else "py"
    src = blend if mode == "blend" else script
    rule("build_source", src.is_file(),
         f"build/{src.name} exists" if src.is_file() else f"build/{name}.blend (or build/{name}.py) is missing")
    size = iface.stat().st_size if iface.is_file() else None
    rule("interface", size is not None and size <= INTERFACE_MAX_BYTES,
         "build/interface.json missing" if size is None else f"interface.json is {size} bytes", size, INTERFACE_MAX_BYTES)
    exporter = job.parent.parent / "checks" / "blend_export.py"

    stats = None
    if want and src.is_file() and size is not None:
        import bpy

        tmp = Path(tempfile.mkdtemp(prefix=f"partcheck-{name}-"))
        # children get their arguments after `--`; our own R2P_PART_ARGS / DSH_ARGS would override those
        child_env = {k: v for k, v in os.environ.items() if k not in ("R2P_PART_ARGS", "DSH_ARGS")}
        try:
            shutil.copy(src, tmp / src.name)
            shutil.copy(iface, tmp / "interface.json")
            (tmp / "out").mkdir()
            stl = tmp / "out" / f"{name}.stl"
            if mode == "blend":
                base = [bpy.app.binary_path, "-b", str(tmp / src.name), "--factory-startup", "--python", str(exporter), "--"]
                try:
                    ins = subprocess.run(base + ["--inspect", "--part", name], cwd=tmp, env=child_env, capture_output=True,
                                         text=True, timeout=a.timeout)
                    line = next((ln for ln in ins.stdout.splitlines() if ln.startswith("INSPECT ")), None)
                    info = json.loads(line[8:]) if line else None
                except subprocess.TimeoutExpired:
                    info = None
                if info is None:
                    rule("inspect", False, f"blend_export.py --inspect gave nothing (is {exporter} there?)")
                else:
                    rule("no_libraries", not info.get("libraries"), f"linked libraries: {info.get('libraries') or 'none'}")
                    vis = info.get("visible_meshes") or []
                    rule("one_visible_mesh", vis == [f"CHOMP_{name}"],
                         f"visible meshes {vis}; want exactly ['CHOMP_{name}'] (helpers go in a hidden 'cutters' collection)")
                    u = info.get("units") or {}
                    mm = abs(float(u.get("scale_length", 0)) - 0.001) < 1e-6 and u.get("length_unit") == "MILLIMETERS"
                    rule("units_mm", mm, f"units {u}; want METRIC, scale_length 0.001, MILLIMETERS")
                    bad = [t.get("name") for t in info.get("text_blocks") or [] if t.get("flagged")]
                    rule("no_code_text", not bad, f"text blocks that import/exec: {bad or 'none'}")
                cmd = base + ["--part", name, "--out", str(tmp / "out")]
            else:
                cmd = [bpy.app.binary_path, "-b", "--factory-startup", "--python", str(tmp / src.name), "--",
                       "--interface", str(tmp / "interface.json"), "--out", str(tmp / "out")]
            try:
                p = subprocess.run(cmd, cwd=tmp, env=child_env, capture_output=True, text=True, timeout=a.timeout)
                log = (p.stdout + p.stderr)[-1500:]
                rule("isolated_build", p.returncode == 0 and stl.is_file(),
                     f"{'exported' if mode == 'blend' else 'built'} alone in {tmp.name}" if stl.is_file()
                     else f"no {name}.stl written (rc {p.returncode}); log tail:\n{log}")
            except subprocess.TimeoutExpired:
                rule("isolated_build", False, f"timed out after {a.timeout}s")
            if stl.is_file():
                stats = mesh_stats(stl)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    if stats and want:
        nm = stats["non_manifold_edges"]
        rule("watertight", nm == 0, f"{nm} non-manifold edges", nm, 0)
        vol = stats["volume_mm3"]
        rule("normals_out", vol > 0, f"signed volume {vol:.1f} mm3 (negative = faces point inward)", round(vol, 1), 0)
        mx = spec.get("max_triangles", 20000)
        rule("triangles", stats["triangles"] <= mx, f"{stats['triangles']} triangles", stats["triangles"], mx)
        tol = spec.get("bbox_tol_mm", 3.0)
        for k in ("min", "max"):
            for i, ax in enumerate("xyz"):
                got, exp = stats["bbox_mm"][k][i], want["bbox_mm"][k][i]
                rule(f"bbox_{k}_{ax}", abs(got - exp) <= tol, f"bbox {k} {ax} = {got:.2f}, spec {exp:.2f} +/- {tol}",
                     round(got, 2), exp)
        vt = spec.get("volume_tol", 0.25)
        ev = want["volume_mm3"]
        rule("volume", abs(abs(vol) - ev) <= vt * ev, f"volume {abs(vol):.0f} mm3, spec {ev:.0f} +/- {vt:.0%}",
             round(abs(vol), 1), ev)
        exported = job / "parts" / f"{name}.stl"
        if exported.is_file():
            ex = mesh_stats(exported)
            d = max(abs(ex["bbox_mm"][k][i] - stats["bbox_mm"][k][i]) for k in ("min", "max") for i in range(3))
            rule("matches_parts_stl", d <= MODULAR_TOL_MM,
                 f"parts/{name}.stl bbox differs from the isolated build by {d:.3f} mm", round(d, 3), MODULAR_TOL_MM)
        else:
            rule("matches_parts_stl", False, f"parts/{name}.stl not exported yet")

    ok = all(r["passed"] for r in results)
    rep = job / "reports" / "parts"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / f"{name}.json").write_text(json.dumps(
        {"schema": "blender.part_check/1", "part": name, "passed": ok, "stats": stats, "results": results}, indent=1))
    for r in results:
        print(f"  {'ok  ' if r['passed'] else 'FAIL'} {name}: {r['rule']} - {r['note']}")
    print(f"VERIFY {name} {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    code = run(_args(sys.argv))
    sys.stdout.flush()
    if "--" in sys.argv:  # direct `blender --python <this> -- ...`: exit with the code
        sys.exit(code)
    # through blender_run the plugin's wrapper finishes the job; read the VERIFY line
