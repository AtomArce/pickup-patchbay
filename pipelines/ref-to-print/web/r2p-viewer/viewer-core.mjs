// Pure helpers for the r2p viewer. No three.js, no DOM: testable in Node.

export const COLOURS = {
  black: 0x2a2a2e,
  white: 0xf2f2ee,
  grey: 0x9aa0a6,
  brown: 0x8b5a2b,
  red: 0x9e2228,
};
export const FALLBACK_COLOUR = 0x6aa3d8;

export function displayColour(name) {
  const key = String(name ?? "").toLowerCase();
  return Object.prototype.hasOwnProperty.call(COLOURS, key) ? COLOURS[key] : FALLBACK_COLOUR;
}

/** root plus every part reachable from it through fixed mates (transitively). Mirrors checks/mate_check.py. */
export function rigidGroup(root, mates) {
  const group = new Set([root]);
  const todo = [root];
  while (todo.length) {
    const cur = todo.pop();
    for (const m of mates || []) {
      if (m.type === "fixed" && (cur === m.a || cur === m.b)) {
        const other = m.a === cur ? m.b : m.a;
        if (!group.has(other)) {
          group.add(other);
          todo.push(other);
        }
      }
    }
  }
  return group;
}

/** {moving, still}: sorted arrays. moving = group of b, still = group of a. */
export function hingeGroups(mate, mates) {
  return {
    moving: [...rigidGroup(mate.b, mates)].sort(),
    still: [...rigidGroup(mate.a, mates)].sort(),
  };
}

export function hinges(manifest) {
  const mates = (manifest && manifest.mates) || [];
  return mates
    .filter((m) => m.type === "hinge")
    .map((m) => {
      const d = m.axis_direction || [0, 0, 1];
      const len = Math.hypot(d[0], d[1], d[2]) || 1;
      const r = Array.isArray(m.range_deg) && m.range_deg.length === 2 ? m.range_deg : [0, 0];
      return {
        name: m.name,
        a: m.a,
        b: m.b,
        origin: m.axis_origin ? [...m.axis_origin] : [0, 0, 0],
        direction: [d[0] / len, d[1] / len, d[2] / len],
        range: [r[0], r[1]],
        moving: hingeGroups(m, mates).moving,
      };
    });
}

function fmt(v) {
  if (typeof v !== "number") return v == null ? "" : String(v);
  return String(Math.round(v * 1000) / 1000);
}

/** Map part -> ["rule value/limit unit", ...] for failed results across reports. */
export function failedParts(reports) {
  const out = new Map();
  for (const rep of reports || []) {
    for (const r of (rep && rep.results) || []) {
      if (r.passed !== false) continue;
      const part = r.part ?? "(job)";
      const vl = r.limit == null ? fmt(r.value) : `${fmt(r.value)}/${fmt(r.limit)}`;
      const text = [r.rule, vl, r.unit].filter((s) => s !== "" && s != null).join(" ");
      if (!out.has(part)) out.set(part, []);
      out.get(part).push(text);
    }
  }
  return out;
}

export function reportSummary(report) {
  const results = (report && report.results) || [];
  const failed = results.filter((r) => r.passed === false).length;
  return { check: report && report.check, passed: !!(report && report.passed), total: results.length, failed };
}

export function jobLabel(job) {
  const next = job.next ? `next ${job.next}` : "all steps done";
  return `${job.job} — ${job.parts} parts, ${next}`;
}

export function parseQuery(search) {
  const p = new URLSearchParams(search || "");
  return { job: p.get("job") || null };
}

// ---- joints, explode, review ----

/** Mates that declare a joint: [{name, a, b, method, joint}]. Old manifests give []. */
export function jointsOf(manifest) {
  return ((manifest && manifest.mates) || [])
    .filter((m) => m.joint && m.joint.method)
    .map((m) => ({ name: m.name, a: m.a, b: m.b, method: m.joint.method, joint: m.joint }));
}

/**
 * Centroid of the points of `posB` (flat xyz array) that lie within `radius` of some point of `posA`,
 * and how many there were. Uses a hash grid, so it is fast on meshes of tens of thousands of vertices.
 */
export function contactCentroid(posA, posB, radius) {
  const cell = Math.max(radius, 1e-6);
  const cellOf = (v) => Math.floor(v / cell);
  const grid = new Map();
  for (let i = 0; i < posA.length; i += 3) {
    const k = `${cellOf(posA[i])},${cellOf(posA[i + 1])},${cellOf(posA[i + 2])}`;
    if (!grid.has(k)) grid.set(k, []);
    grid.get(k).push(i);
  }
  const sum = [0, 0, 0];
  let n = 0;
  const r2 = radius * radius;
  for (let j = 0; j < posB.length; j += 3) {
    const x = posB[j], y = posB[j + 1], z = posB[j + 2];
    const cx = cellOf(x), cy = cellOf(y), cz = cellOf(z);
    let hit = false;
    for (let dx = -1; dx <= 1 && !hit; dx++) {
      for (let dy = -1; dy <= 1 && !hit; dy++) {
        for (let dz = -1; dz <= 1 && !hit; dz++) {
          const idx = grid.get(`${cx + dx},${cy + dy},${cz + dz}`);
          if (!idx) continue;
          for (const i of idx) {
            const ex = posA[i] - x, ey = posA[i + 1] - y, ez = posA[i + 2] - z;
            if (ex * ex + ey * ey + ez * ez <= r2) { hit = true; break; }
          }
        }
      }
    }
    if (hit) { sum[0] += x; sum[1] += y; sum[2] += z; n++; }
  }
  return { centroid: n ? sum.map((v) => v / n) : null, count: n };
}

/** [from, to] points of a pin joint's axis line, spanning the part's bbox along axis_direction. */
export function pinSpan(joint, bbox) {
  const d = joint.axis_direction || [0, 0, 1];
  const len = Math.hypot(d[0], d[1], d[2]) || 1;
  const u = [d[0] / len, d[1] / len, d[2] / len];
  const o = joint.axis_origin || [0, 0, 0];
  let lo = Infinity, hi = -Infinity;
  const [mn, mx] = bbox ? [bbox.min, bbox.max] : [[-5, -5, -5], [5, 5, 5]];
  for (const x of [mn[0], mx[0]]) for (const y of [mn[1], mx[1]]) for (const z of [mn[2], mx[2]]) {
    const t = (x - o[0]) * u[0] + (y - o[1]) * u[1] + (z - o[2]) * u[2];
    lo = Math.min(lo, t);
    hi = Math.max(hi, t);
  }
  return [o.map((v, i) => v + u[i] * lo), o.map((v, i) => v + u[i] * hi)];
}

/** Offset (xyz) that moves a part outward from the assembly centre; amount 0 = assembled. */
export function explodeOffset(centre, partCentre, amount) {
  return partCentre.map((v, i) => (v - centre[i]) * amount);
}

export function bboxCentre(b) {
  return b ? b.min.map((v, i) => (v + b.max[i]) / 2) : [0, 0, 0];
}

/** ?t=TOKEN (review token) and ?task=Tn (the plan task a verdict answers) from a query string. */
export function parseReviewQuery(search) {
  const p = new URLSearchParams(search || "");
  return { token: p.get("t") || null, task: p.get("task") || null };
}

/** The POST /api/review body for a comment (text) or a verdict (approve | revise). */
export function reviewBody({ job, part, joint, xyz, text, verdict, task }) {
  const body = { job, part };
  if (joint) body.joint = joint;
  if (xyz) body.xyz = xyz.map((v) => Math.round(v * 100) / 100);
  if (text) body.text = text;
  if (verdict) body.verdict = verdict;
  if (verdict && task) body.task = task;
  return body;
}
