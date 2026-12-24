# Viewing dsh runs from a phone

`viewer.serve` can expose the jobs of dsh runs (git worktrees) next to the normal `jobs/` folder, and the page can open straight on one job.

## `--runs-glob GLOB` (repeatable)

```bash
uv run python -m viewer.serve --tailnet \
  --runs-glob '/home/atom/dsh-work/pickup-patchbay/*/pipelines/ref-to-print'
```

- Each match of the glob is a pipeline folder. Its `jobs/<job>/` folders (those with a `parts.manifest.json`) are served as job id `<RUN>--<job>`.
- **RUN rule:** the path component at the position of the glob's first wildcard component, i.e. the worktree folder name (`PPB-B01` for `.../pickup-patchbay/PPB-B01/pipelines/ref-to-print`). A glob with no wildcard falls back to the match's 3rd-from-last path component. RUN and job names must be `[A-Za-z0-9._-]` and not start with a dot, or the entry is skipped.
- The glob is rescanned on every `/api/jobs` and every job file request, so runs that appear while the viewer is up show up on the next load or reload.
- `/api/jobs` lists them like normal jobs, with an extra `"run": "<RUN>"`. Normal jobs win on an id clash.
- Same allow-list as normal jobs: the manifests and state/brief JSON, `reports/*.json`, `parts/*.stl`, `views/**/*.png`. (The viewer has no form view, so `form/*.obj` is not served.)
- Every path is resolved and must stay inside the matched folder: `../` and symlinks pointing out are 404, and a job folder that is a symlink out of its run is not listed. Unknown runs are 404.
- Without `--runs-glob` nothing changes. The server stays 127.0.0.1-only, GET/HEAD only, Host-checked, and writes nothing.

## `?job=<id>` deep link

`/web/r2p-viewer/?job=<id>` selects that job on load. Switching job in the panel updates the URL (`history.replaceState`), so the address bar is always shareable. An unknown id shows the job list, opens the panel and says so in the status line.

Phone URL (Telegram caption link; replace `<viewer-host>` with your own):

```
https://<viewer-host>:8445/web/r2p-viewer/?job=PPB-B01--chain-chomp-blender
```

## Phone use

The panel starts collapsed on narrow screens (Panel button, top left). One finger rotates, two fingers pinch-zoom and pan. "Reload job" in the panel re-fetches the job's manifest, reports and STLs (and the job list) without moving the camera, to pick up newer parts.
