import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import {
  displayColour, hinges, failedParts, reportSummary, jobLabel, parseQuery,
  jointsOf, contactCentroid, pinSpan, explodeOffset, bboxCentre, parseReviewQuery, reviewBody,
} from "./viewer-core.mjs";

THREE.Object3D.DEFAULT_UP.set(0, 0, 1); // Z up, millimetres

const $ = (id) => document.getElementById(id);
const host = $("canvas-host");
const statusEl = $("status");
function setStatus(msg, isErr = false) {
  statusEl.textContent = msg;
  statusEl.classList.toggle("err", isErr);
  if (isErr) console.error(msg);
}

// ---- scene ----
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(window.devicePixelRatio);
host.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 1, 5000);
camera.position.set(250, -350, 250);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xffffff, 0x556070, 1.0));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(200, -300, 400);
scene.add(sun);
const axes = new THREE.AxesHelper(60);
axes.visible = false;
scene.add(axes);

function setBackground() {
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  scene.background = new THREE.Color(dark ? 0x1a1c21 : 0xeceef2);
}
setBackground();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", setBackground);

function resize() {
  const w = host.clientWidth || window.innerWidth, h = host.clientHeight || window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();

let st = null; // per-job state (declared before the render loop reads it)
(function loop() {
  requestAnimationFrame(loop);
  controls.update();
  if (st) for (const m of st.markers) if (m.billboard) m.obj.quaternion.copy(camera.quaternion); // rings face the viewer
  renderer.render(scene, camera);
})();

// ---- state ----
let jobs = [];
let loadToken = 0;
const jobGroup = new THREE.Group();
scene.add(jobGroup);
let bedGroup = null;
let selectedName = null;
let selectedJoint = null;   // joint (mate) name, or null
let pickPoint = null;       // [x, y, z] of the last click on a part, sent as xyz with a comment
const RED = new THREE.Color(0xd03a3a);
const query = parseReviewQuery(location.search); // t = review token, task = plan task a verdict answers

function clearJob() {
  for (const o of [...jobGroup.children]) jobGroup.remove(o);
  if (st) {
    for (const m of st.markers) m.obj.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    for (const p of st.parts.values()) { p.mesh.geometry.dispose(); p.mesh.material.dispose(); }
  }
  if (bedGroup) { scene.remove(bedGroup); bedGroup = null; }
  st = null; selectedName = null; selectedJoint = null; pickPoint = null;
  $("joints").innerHTML = '<li class="muted">none declared</li>';
  $("review").hidden = true;
  $("parts").innerHTML = ""; $("hinges").innerHTML = '<span class="muted">none</span>';
  $("checks").innerHTML = '<li class="muted">none</li>';
  $("selected").textContent = "Click a part to select it.";
}

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function loadJob(name, keepCamera = false) {
  const token = ++loadToken;
  clearJob();
  const entry = jobs.find((j) => j.job === name);
  if (!entry) { setStatus(`Unknown job: ${name}`, true); return; }
  try {
    setStatus(`Loading ${name} manifest…`);
    const base = `/jobs/${encodeURIComponent(name)}`;
    const manifest = await getJson(`${base}/parts.manifest.json`);
    const errors = [];
    const [printer, reports] = await Promise.all([
      entry.printer ? getJson(`/printer/${encodeURIComponent(entry.printer)}.json`).catch((e) => { errors.push(e.message); return null; }) : null,
      Promise.all((entry.reports || []).map((p) => getJson(`${base}/${p}`).catch((e) => { errors.push(e.message); return null; }))),
    ]);
    if (token !== loadToken) return;
    const goodReports = reports.filter(Boolean);
    const failed = failedParts(goodReports);

    const loader = new STLLoader();
    let done = 0;
    const total = manifest.parts.length;
    setStatus(`Loading STLs 0/${total}…`);
    const parts = new Map();
    await Promise.all(manifest.parts.map(async (p) => {
      try {
        const geom = await loader.loadAsync(`${base}/${p.stl}`);
        if (!geom.getAttribute("normal")) geom.computeVertexNormals();
        const mat = new THREE.MeshStandardMaterial({ color: displayColour(p.colour), roughness: 0.6, metalness: 0.05, side: THREE.DoubleSide });
        const mesh = new THREE.Mesh(geom, mat);
        mesh.userData.part = p.name;
        parts.set(p.name, { info: p, mesh, visible: true });
      } catch (e) {
        errors.push(`${p.name}: ${e.message || e}`);
      }
      done++;
      if (token === loadToken) setStatus(`Loading STLs ${done}/${total}…`);
    }));
    if (token !== loadToken) return;

    st = { name, manifest, printer, reports: goodReports, failed, parts, pivots: [], markers: [] };
    buildHinges(manifest);
    for (const p of parts.values()) if (!p.mesh.parent) jobGroup.add(p.mesh);
    for (const p of parts.values()) { applyMaterial(p); p.base = p.mesh.position.clone(); }
    buildJoints(manifest);
    applyExplode();
    buildPartsList();
    buildChecks();
    buildBed();
    if (!keepCamera) resetView();
    setStatus(errors.length ? `Loaded ${parts.size}/${total} parts; problems: ${errors.join("; ")}` : `Loaded ${parts.size} parts.`, errors.length > 0);
  } catch (e) {
    if (token === loadToken) setStatus(`Failed to load ${name}: ${e.message || e}`, true);
  }
}

// ---- hinges ----
function buildHinges(manifest) {
  const box = $("hinges");
  const hs = hinges(manifest);
  if (!hs.length) return;
  box.innerHTML = "";
  const used = new Set();
  for (const h of hs) {
    const pivot = new THREE.Group();
    pivot.position.fromArray(h.origin);
    jobGroup.add(pivot);
    for (const pn of h.moving) {
      const p = st.parts.get(pn);
      if (!p || used.has(pn)) continue; // a part moves with only the first hinge that claims it
      used.add(pn);
      p.mesh.position.set(-h.origin[0], -h.origin[1], -h.origin[2]); // so rotation is about the axis origin
      pivot.add(p.mesh);
    }
    const axis = new THREE.Vector3().fromArray(h.direction);
    const wrap = document.createElement("div");
    wrap.className = "hinge";
    const label = document.createElement("label");
    const text = document.createElement("span");
    const slider = document.createElement("input");
    slider.type = "range"; slider.min = h.range[0]; slider.max = h.range[1]; slider.step = 0.5; slider.value = h.range[0];
    slider.disabled = h.range[0] === h.range[1];
    const update = () => {
      const deg = Number(slider.value);
      pivot.quaternion.setFromAxisAngle(axis, THREE.MathUtils.degToRad(deg));
      applyExplode();
      text.textContent = `${h.name} ${h.range[0]}°…${h.range[1]}° = ${deg.toFixed(1)}°`;
    };
    slider.addEventListener("input", update);
    label.append(text, slider);
    wrap.append(label);
    box.append(wrap);
    update();
  }
}

// ---- explode: parts move outward from the assembly centre; markers ride on their part b ----
function applyExplode() {
  if (!st) return;
  const amount = Number($("explode").value) || 0;
  const boxes = [...st.parts.values()].map((p) => p.info.bbox_mm).filter(Boolean);
  if (!boxes.length) return;
  const lo = [0, 1, 2].map((i) => Math.min(...boxes.map((b) => b.min[i])));
  const hi = [0, 1, 2].map((i) => Math.max(...boxes.map((b) => b.max[i])));
  const centre = bboxCentre({ min: lo, max: hi });
  for (const p of st.parts.values()) {
    if (!p.base) continue;
    const off = new THREE.Vector3(...explodeOffset(centre, bboxCentre(p.info.bbox_mm), amount));
    const parent = p.mesh.parent;
    if (parent && parent !== jobGroup) off.applyQuaternion(parent.quaternion.clone().invert()); // into the pivot's frame
    p.mesh.position.copy(p.base).add(off);
  }
}
$("explode").addEventListener("input", applyExplode);

// ---- joints: a marker per declared joint, drawn in assembled coordinates as a child of part b ----
const MARK = { glue_seat: 0xe8a317, pin: 0x2f6fdb, notch_key: 0x9b59d0 };

function buildJoints(manifest) {
  const list = jointsOf(manifest);
  if (!list.length) return;
  const ul = $("joints");
  ul.innerHTML = "";
  const size = [...st.parts.values()].reduce((m, p) => {
    const b = p.info.bbox_mm;
    return b ? Math.max(m, ...b.max.map((v, i) => v - b.min[i])) : m;
  }, 20);
  const s = Math.max(size * 0.03, 1.5);
  const positions = (name) => st.parts.get(name)?.mesh.geometry.getAttribute("position")?.array;
  for (const j of list) {
    const pa = st.parts.get(j.a), pb = st.parts.get(j.b);
    if (!pa || !pb) continue;
    const colour = MARK[j.method] || 0xffffff;
    const mat = new THREE.MeshBasicMaterial({ color: colour, depthTest: false, transparent: true, opacity: 0.9, side: THREE.DoubleSide });
    const line = new THREE.LineBasicMaterial({ color: colour, depthTest: false });
    const contact = contactCentroid(positions(j.a) || [], positions(j.b) || [], 1.0).centroid
      || bboxCentre(pb.info.bbox_mm);
    let obj, billboard = false;
    if (j.method === "pin") {
      const [p0, p1] = pinSpan(j.joint, (j.joint.fixed_end === "b" ? pb : pa).info.bbox_mm);
      obj = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...p0), new THREE.Vector3(...p1)]), line);
    } else if (j.method === "notch_key") {
      const from = new THREE.Vector3(...bboxCentre(pb.info.bbox_mm));
      const dir = new THREE.Vector3(...contact).sub(from);
      const len = Math.max(dir.length(), 1e-6);
      obj = new THREE.ArrowHelper(dir.normalize(), from, Math.max(len, s * 3), colour, s, s * 0.6);
      obj.line.material.depthTest = false; obj.cone.material.depthTest = false;
    } else {
      obj = new THREE.Mesh(new THREE.RingGeometry(s * 0.7, s, 32), mat);
      obj.position.set(...contact);
      billboard = true;
    }
    obj.renderOrder = 10;
    obj.userData.joint = j.name;
    if (!billboard) obj.traverse((o) => { o.userData.joint = j.name; });
    pb.mesh.add(obj);
    const marker = { name: j.name, obj, billboard, centre: contact, part: j.b };
    st.markers.push(marker);
    const li = document.createElement("li");
    li.dataset.joint = j.name;
    const nm = document.createElement("span");
    nm.className = "jname"; nm.textContent = j.name;
    nm.addEventListener("click", () => selectJoint(j.name));
    const method = document.createElement("span");
    method.className = "method"; method.textContent = ` ${j.method} (${j.a} / ${j.b})`;
    li.append(nm, method);
    ul.append(li);
  }
  setJointsVisible($("t-joints").checked);
}

function setJointsVisible(on) {
  if (st) for (const m of st.markers) m.obj.visible = on;
}
$("t-joints").addEventListener("change", (e) => setJointsVisible(e.target.checked));

function selectJoint(name) {
  const m = st && st.markers.find((x) => x.name === name);
  if (!m) return;
  const prev = selectedName && st.parts.get(selectedName);
  selectedName = null;
  if (prev) applyMaterial(prev);
  selectedJoint = name;
  pickPoint = m.centre;
  for (const li of $("parts").children) li.classList.remove("sel");
  for (const li of $("joints").children) li.classList.toggle("sel", li.dataset.joint === name);
  const j = jointsOf(st.manifest).find((x) => x.name === name);
  const fails = [...(st.failed.get(name) || []), ...(st.failed.get(j.b) || [])];
  $("selected").textContent = `${name}: ${j.method} joint, ${j.a} / ${j.b}\n` + Object.entries(j.joint)
    .filter(([k]) => k !== "method").map(([k, v]) => `${k} ${JSON.stringify(v)}`).join(", ")
    + (fails.length ? `\nFails: ${fails.join("; ")}` : "");
  $("selected").style.whiteSpace = "pre-wrap";
  showReview(`joint ${name}`, j.b);
}

// ---- review: Comment / Approve / Send back on the selected part or joint ----
let reviewPart = null;

function showReview(label, part) {
  reviewPart = part;
  $("review").hidden = false;
  $("rv-target").textContent = label;
  const ok = !!query.token;
  for (const id of ["rv-comment", "rv-approve", "rv-revise"]) $(id).disabled = !ok;
  setReviewStatus(ok ? "" : "Open the link with &t=TOKEN (printed by viewer.serve) to review.", !ok);
}

function setReviewStatus(msg, isErr = false, isOk = false) {
  const el = $("rv-status");
  el.textContent = msg;
  el.classList.toggle("err", isErr);
  el.classList.toggle("ok", isOk);
}

async function sendReview(verdict) {
  if (!st || !reviewPart) return;
  const text = $("rv-text").value.trim();
  if (verdict === "revise" && !text) { setReviewStatus("Write what to change first.", true); return; }
  if (!verdict && !text) { setReviewStatus("Write a comment first.", true); return; }
  const body = reviewBody({ job: st.name, part: reviewPart, joint: selectedJoint, xyz: pickPoint, text, verdict, task: query.task });
  setReviewStatus("Sending…");
  try {
    const r = await fetch("/api/review", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Review-Token": query.token || "" },
      body: JSON.stringify(body),
    });
    const reply = await r.json().catch(() => ({}));
    if (!r.ok || !reply.ok) { setReviewStatus(`Not saved: ${reply.error || "HTTP " + r.status}`, true); return; }
    $("rv-text").value = "";
    const plan = reply.plan ? ` (plan: ${reply.plan}${reply.detail ? ", " + reply.detail : ""})` : "";
    setReviewStatus(`Saved ${reply.recorded}${plan}.`, reply.plan === "failed", reply.plan !== "failed");
  } catch (e) {
    setReviewStatus(`Not saved: ${e.message || e}`, true);
  }
}
$("rv-comment").addEventListener("click", () => sendReview(null));
$("rv-approve").addEventListener("click", () => sendReview("approve"));
$("rv-revise").addEventListener("click", () => sendReview("revise"));

// ---- parts ----
function applyMaterial(p) {
  const bad = st.failed.has(p.info.name);
  const m = p.mesh.material;
  m.emissive = bad ? RED : new THREE.Color(0x000000);
  m.emissiveIntensity = bad ? 0.45 : 0;
  m.wireframe = $("t-wire").checked;
  if (p.info.name === selectedName) { m.emissive = new THREE.Color(0x2f6fdb); m.emissiveIntensity = 0.5; }
  p.mesh.visible = p.visible;
}

function buildPartsList() {
  const ul = $("parts");
  for (const [name, p] of st.parts) {
    const li = document.createElement("li");
    li.dataset.part = name;
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = true;
    cb.addEventListener("change", () => { p.visible = cb.checked; applyMaterial(p); });
    const sw = document.createElement("span");
    sw.className = "sw";
    sw.style.background = "#" + displayColour(p.info.colour).toString(16).padStart(6, "0");
    const nm = document.createElement("span");
    nm.className = "name"; nm.textContent = name;
    nm.addEventListener("click", () => select(name));
    li.append(cb, sw, nm);
    if (st.failed.has(name)) {
      li.classList.add("fail");
      li.title = st.failed.get(name).join("\n");
    }
    ul.append(li);
  }
}

$("show-all").addEventListener("click", (ev) => {
  ev.preventDefault();
  if (!st) return;
  for (const p of st.parts.values()) { p.visible = true; applyMaterial(p); }
  for (const cb of $("parts").querySelectorAll("input")) cb.checked = true;
});

function select(name) {
  const prev = selectedName && st.parts.get(selectedName);
  selectedName = name;
  selectedJoint = null;
  pickPoint = null;
  if (prev) applyMaterial(prev);
  const p = name && st.parts.get(name);
  for (const li of $("parts").children) li.classList.toggle("sel", li.dataset.part === name);
  for (const li of $("joints").children) li.classList.remove("sel");
  if (!p) { $("selected").textContent = "Click a part to select it."; $("review").hidden = true; return; }
  applyMaterial(p);
  showReview(name, name);
  const b = p.info.bbox_mm;
  const size = b ? b.max.map((v, i) => (v - b.min[i]).toFixed(1)).join(" × ") : "?";
  const vol = p.info.volume_mm3 != null ? `${Math.round(p.info.volume_mm3)} mm³` : "?";
  const fails = st.failed.get(name);
  $("selected").textContent = `${name}: ${size} mm, volume ${vol}` + (fails ? `\nFails: ${fails.join("; ")}` : "");
  $("selected").style.whiteSpace = "pre-wrap";
}

function buildChecks() {
  const ul = $("checks");
  if (!st.reports.length) return;
  ul.innerHTML = "";
  for (const rep of st.reports) {
    const s = reportSummary(rep);
    const li = document.createElement("li");
    li.innerHTML = `<span class="${s.passed ? "pass" : "fail"}">${s.passed ? "PASS" : "FAIL"}</span> `;
    li.append(`${s.check}` + (s.failed ? ` (${s.failed} failed of ${s.total})` : ` (${s.total})`));
    ul.append(li);
  }
}

// ---- bed ----
function buildBed() {
  const vol = st.printer && st.printer.build_volume_mm;
  if (!vol || !st.parts.size) return;
  const box = new THREE.Box3();
  for (const p of st.parts.values()) {
    const b = p.info.bbox_mm;
    if (!b) continue;
    box.expandByPoint(new THREE.Vector3(...b.min));
    box.expandByPoint(new THREE.Vector3(...b.max));
  }
  if (box.isEmpty()) return;
  const cx = (box.min.x + box.max.x) / 2, cy = (box.min.y + box.max.y) / 2, z0 = box.min.z;
  bedGroup = new THREE.Group();
  const [bx, by, bz] = vol;
  const rect = new THREE.LineLoop(
    new THREE.BufferGeometry().setFromPoints([[-bx / 2, -by / 2], [bx / 2, -by / 2], [bx / 2, by / 2], [-bx / 2, by / 2]].map(([x, y]) => new THREE.Vector3(x, y, 0))),
    new THREE.LineBasicMaterial({ color: 0x2f6fdb }));
  const wire = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(bx, by, bz).translate(0, 0, bz / 2)),
    new THREE.LineBasicMaterial({ color: 0x8a94a6, transparent: true, opacity: 0.5 }));
  bedGroup.add(rect, wire);
  bedGroup.position.set(cx, cy, z0);
  bedGroup.visible = $("t-bed").checked;
  scene.add(bedGroup);
}

// ---- view ----
function resetView() {
  const box = new THREE.Box3();
  jobGroup.updateMatrixWorld(true);
  for (const p of st ? st.parts.values() : []) if (p.visible) box.union(new THREE.Box3().setFromObject(p.mesh));
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3());
  const r = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1);
  const dist = r / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.1;
  camera.near = Math.max(dist / 1000, 0.1);
  camera.far = dist * 20 + 2000;
  camera.updateProjectionMatrix();
  camera.position.copy(c).add(new THREE.Vector3(0.6, -0.8, 0.6).normalize().multiplyScalar(dist));
  controls.target.copy(c);
  controls.update();
}
$("reset-view").addEventListener("click", resetView);
$("t-bed").addEventListener("change", (e) => { if (bedGroup) bedGroup.visible = e.target.checked; });
$("t-axes").addEventListener("change", (e) => { axes.visible = e.target.checked; });
$("t-wire").addEventListener("change", () => { if (st) for (const p of st.parts.values()) applyMaterial(p); });
$("screenshot").addEventListener("click", () => {
  renderer.render(scene, camera);
  const a = document.createElement("a");
  a.href = renderer.domElement.toDataURL("image/png");
  a.download = `${st ? st.name : "r2p"}.png`;
  a.click();
});
$("panel-toggle").addEventListener("click", () => {
  const c = $("panel").classList.toggle("collapsed");
  $("panel-toggle").setAttribute("aria-expanded", String(!c));
});
if (window.innerWidth <= 700) $("panel").classList.add("collapsed");

// ---- picking ----
const ray = new THREE.Raycaster();
const ndc = new THREE.Vector2();
function pickHit(ev) {
  if (!st) return null;
  const r = renderer.domElement.getBoundingClientRect();
  ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const meshes = [...st.parts.values()].filter((p) => p.visible).map((p) => p.mesh);
  return ray.intersectObjects(meshes, false)[0] || null;
}
function pick(ev) {
  const hit = pickHit(ev);
  return hit ? hit.object.userData.part : null;
}
/** A joint marker under the pointer, if the markers are shown. Lines get a wide threshold so a thin pin is clickable. */
function pickJoint(ev) {
  if (!st || !st.markers.length || !$("t-joints").checked) return null;
  ray.params.Line.threshold = 1.5;
  const hit = ray.intersectObjects(st.markers.map((m) => m.obj), true)[0]; // ray was set by pickHit's last call
  return hit ? hit.object.userData.joint || (hit.object.parent && hit.object.parent.userData.joint) || null : null;
}
const hover = $("hover");
renderer.domElement.addEventListener("pointermove", (ev) => {
  const name = pick(ev);
  hover.hidden = !name;
  if (name) { hover.textContent = name; hover.style.left = ev.clientX + 12 + "px"; hover.style.top = ev.clientY + 12 + "px"; }
});
renderer.domElement.addEventListener("pointerleave", () => { hover.hidden = true; });
let down = null;
renderer.domElement.addEventListener("pointerdown", (ev) => { down = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener("pointerup", (ev) => {
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 4) return; // a drag, not a click
  const hit = pickHit(ev); // also aims the ray for pickJoint
  const joint = pickJoint(ev);
  if (joint) { selectJoint(joint); return; }
  select(hit ? hit.object.userData.part : null);
  if (hit && selectedName) pickPoint = ray.ray.at(hit.distance, new THREE.Vector3()).toArray();
});

// ---- reload: re-fetch the job's files, keep the camera ----
async function reloadJob() {
  const name = $("job").value;
  if (!name) return;
  try {
    const data = await getJson("/api/jobs");
    jobs = data.jobs || jobs;
  } catch (e) { /* keep the old list; loadJob reports real failures */ }
  loadJob(name, true);
}

// ---- boot ----
async function boot() {
  try {
    const data = await getJson("/api/jobs");
    jobs = data.jobs || [];
    const sel = $("job");
    for (const j of jobs) {
      const o = document.createElement("option");
      o.value = j.job; o.textContent = jobLabel(j);
      sel.append(o);
    }
    if (!jobs.length) { setStatus("No jobs with a parts.manifest.json found.", true); return; }
    const want = parseQuery(location.search).job;
    const known = jobs.some((j) => j.job === want);
    sel.value = known ? want : jobs[0].job;
    sel.addEventListener("change", () => {
      const u = new URL(location.href);
      u.searchParams.set("job", sel.value);
      history.replaceState(null, "", u);
      loadJob(sel.value);
    });
    $("reload").addEventListener("click", reloadJob);
    if (want && !known) {
      // keep the list usable: show the notice, open the panel, load nothing until a job is picked
      sel.selectedIndex = -1;
      $("panel").classList.remove("collapsed");
      setStatus(`Unknown job "${want}". Pick one from the list.`, true);
      return;
    }
    loadJob(sel.value);
  } catch (e) {
    setStatus(`Could not load /api/jobs: ${e.message || e}`, true);
  }
}
boot();
