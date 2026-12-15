import * as THREE from "./vendor/three.module.min.js";
import { evalColormap, srgbToLinear } from "./colormaps.js";
import { buildCortexMesh, buildScalpMeshes, decodeB64, disposeCortexMesh } from "./scalp_cortex_meshes.js";

const REQUIRED_SURFACE_ID = "fsaverage-ico5-pial-gnm";
const REQUIRED_NPZ_SHA256 = "7b5440bcc850a97af630fd21abff091b5fb550a0d315a68c6836199964453828";
const EXPECTED_TOTAL_VERTICES = 20484;
const EXPECTED_HEMI_VERTICES = 10242;

const host = document.getElementById("canvas-host");
const centerNotice = document.getElementById("center-notice");
const tooltip = document.getElementById("vertex-tooltip");
const colorbarCanvas = document.getElementById("colorbar-canvas");
const colorbarCard = document.getElementById("colorbar-card");

const renderer = new THREE.WebGLRenderer({
  antialias: true, alpha: false, preserveDrawingBuffer: true, powerPreference: "high-performance",
});
renderer.setClearColor(0xf4f7fb, 1);
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(host.clientWidth || 600, host.clientHeight || 440);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.12;
host.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, (host.clientWidth || 600) / Math.max(1, host.clientHeight || 440), 0.05, 30);
scene.add(new THREE.HemisphereLight(0xffffff, 0xd8e2ee, 1.2));
const keyLight = new THREE.DirectionalLight(0xffffff, 1.08); keyLight.position.set(1.6, 2.4, 2.2); scene.add(keyLight);
const fillLight = new THREE.DirectionalLight(0xe6f0fa, 0.56); fillLight.position.set(-2.2, 0.8, 1.5); scene.add(fillLight);
const rimLight = new THREE.DirectionalLight(0xffffff, 0.45); rimLight.position.set(0.0, 1.5, -2.5); scene.add(rimLight);

const rootGroup = new THREE.Group();
scene.add(rootGroup);

const camState = { yaw: 1.48, pitch: 0.14, distance: 2.38, target: new THREE.Vector3(0, -0.02, 0), dragging: false, panning: false, lastX: 0, lastY: 0 };
const state = {
  colormap: "turbo",
  showShell: true,
  xrayCortex: true,
  scalpData: null,
  scalpDepth: null,
  scalpFrosted: null,
  cortexMesh: null,
  cortexSolidMat: null,
  cortexXrayMat: null,
  cortexData: null,
  peakGroup: null,
  scores: null,
  maxScore: 1e-6,
  peakGlobal: -1,
  hasValidValues: false,
};

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();

function evalInferno01(t) {
  const c = Math.max(0, Math.min(1, t));
  if (c < 0.5) {
    const f = c * 2;
    return [(140 + 97 * f) / 255, (36 + 69 * f) / 255, (108 - 71 * f) / 255];
  }
  const f2 = (c - 0.5) * 2;
  return [(237 + 15 * f2) / 255, (105 + 139 * f2) / 255, (37 + 127 * f2) / 255];
}

function evalSourceColor01(norm, ao, cmap) {
  let r = (188 / 255) * ao, g = (198 / 255) * ao, b = (212 / 255) * ao;
  if (norm > 0.16) {
    const t = Math.max(0, Math.min(1, (norm - 0.16) / 0.84));
    const blend = Math.pow(t, 0.65);
    const [hr, hg, hb] = cmap === "inferno" ? evalInferno01(0.35 + 0.65 * t) : evalColormap(0.18 + 0.82 * t, cmap);
    const shade = 0.92 + 0.08 * ao;
    r = r * (1 - blend) + hr * shade * blend;
    g = g * (1 - blend) + hg * shade * blend;
    b = b * (1 - blend) + hb * shade * blend;
  }
  return [r, g, b];
}

function redrawColorbar() {
  const ctx = colorbarCanvas.getContext("2d");
  const w = colorbarCanvas.width, h = colorbarCanvas.height;
  const img = ctx.createImageData(w, h);
  for (let row = 0; row < h; row++) {
    const norm = 1.0 - row / Math.max(1, h - 1);
    const [r, g, b] = evalSourceColor01(norm, 1.0, state.colormap);
    const rr = Math.round(r * 255), gg = Math.round(g * 255), bb = Math.round(b * 255);
    for (let col = 0; col < w; col++) {
      const off = (row * w + col) * 4;
      img.data[off] = rr; img.data[off + 1] = gg; img.data[off + 2] = bb; img.data[off + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  const mx = state.hasValidValues ? state.maxScore : 1.0;
  document.getElementById("tick-max").textContent = mx.toFixed(2);
  document.getElementById("tick-mid").textContent = (mx * 0.5).toFixed(2);
  document.getElementById("tick-min").textContent = "0.00";
}

function updateCamera() {
  const cp = Math.cos(camState.pitch);
  camera.position.set(
    camState.target.x + camState.distance * Math.sin(camState.yaw) * cp,
    camState.target.y + camState.distance * Math.sin(camState.pitch),
    camState.target.z + camState.distance * Math.cos(camState.yaw) * cp
  );
  camera.lookAt(camState.target);
}

function ensurePeakMarker() {
  if (state.peakGroup) return state.peakGroup;
  const grp = new THREE.Group();
  const core = new THREE.Mesh(
    new THREE.SphereGeometry(0.022, 20, 16),
    new THREE.MeshBasicMaterial({ color: 0xdc2626 })
  );
  const halo = new THREE.Mesh(
    new THREE.SphereGeometry(0.036, 20, 16),
    new THREE.MeshBasicMaterial({ color: 0xfef08a, transparent: true, opacity: 0.45, depthWrite: false })
  );
  grp.add(core, halo);
  grp.renderOrder = 6;
  grp.visible = false;
  rootGroup.add(grp);
  state.peakGroup = grp;
  return grp;
}

function applyMaterialAndShellVisibility() {
  const active = !!state.cortexMesh && state.hasValidValues;
  if (state.scalpDepth) state.scalpDepth.visible = state.showShell && !!state.cortexMesh;
  if (state.scalpFrosted) state.scalpFrosted.visible = state.showShell && !!state.cortexMesh;
  if (state.cortexMesh) {
    state.cortexMesh.visible = true;
    state.cortexMesh.material = state.xrayCortex ? state.cortexXrayMat : state.cortexSolidMat;
    if (state.cortexMesh.userData?.hindbrainMesh) {
      state.cortexMesh.userData.hindbrainMesh.visible = true;
    }
  }
  if (state.peakGroup) state.peakGroup.visible = active && state.peakGlobal >= 0;
  colorbarCard.style.display = active ? "block" : "none";
}

function repaintCortex() {
  if (!state.cortexMesh || !state.cortexData) return;
  const colAttr = state.cortexMesh.geometry.getAttribute("color");
  const arr = colAttr.array;
  const sulc = state.cortexData.sulc;
  const n = state.cortexData.vCount;
  for (let i = 0; i < n; i++) {
    const ao = 0.84 + 0.16 * Math.max(-1, Math.min(1, sulc[i] || 0));
    const norm = state.hasValidValues && state.scores ? Math.max(0, Math.min(1, state.scores[i] / state.maxScore)) : 0;
    const [r, g, b] = evalSourceColor01(norm, ao, state.colormap);
    arr[i * 3] = srgbToLinear(r);
    arr[i * 3 + 1] = srgbToLinear(g);
    arr[i * 3 + 2] = srgbToLinear(b);
  }
  colAttr.needsUpdate = true;

  if (state.hasValidValues && state.peakGlobal >= 0 && state.peakGlobal < n) {
    const grp = ensurePeakMarker();
    const v = state.cortexData.normVerts;
    grp.position.set(v[state.peakGlobal * 3], v[state.peakGlobal * 3 + 1], v[state.peakGlobal * 3 + 2]);
  }
  redrawColorbar();
  applyMaterialAndShellVisibility();
}

function loadScalp(payload) {
  if (state.scalpDepth) { rootGroup.remove(state.scalpDepth); state.scalpDepth.geometry.dispose(); }
  if (state.scalpFrosted) { rootGroup.remove(state.scalpFrosted); state.scalpFrosted.geometry.dispose(); }
  const built = buildScalpMeshes(payload);
  state.scalpDepth = built.depthMesh;
  state.scalpFrosted = built.frostedMesh;
  state.scalpData = built.scalpData;
  rootGroup.add(state.scalpDepth, state.scalpFrosted);
  applyMaterialAndShellVisibility();
}

function loadCortex(payload) {
  if (!state.scalpData || !payload) return;
  if (payload.model_id !== REQUIRED_SURFACE_ID || payload.vertex_count !== EXPECTED_TOTAL_VERTICES ||
      (payload.npz_sha256 || "").toLowerCase() !== REQUIRED_NPZ_SHA256) {
    showNotice("显示表面与 fsaverage-ico5-pial-gnm 基线不匹配，已拒绝加载。", true);
    return;
  }
  if (state.cortexMesh) {
    if (state.cortexMesh.userData?.hindbrainMesh) rootGroup.remove(state.cortexMesh.userData.hindbrainMesh);
    rootGroup.remove(state.cortexMesh);
    disposeCortexMesh(state.cortexMesh);
  }
  const built = buildCortexMesh(payload, state.scalpData.mapPoint);
  state.cortexMesh = built.mesh;
  state.cortexSolidMat = built.solidMaterial;
  state.cortexXrayMat = new THREE.MeshStandardMaterial({
    vertexColors: true, roughness: 0.42, metalness: 0.02,
    transparent: true, opacity: 0.78, depthWrite: true,
  });
  state.cortexData = built.cortexData;
  rootGroup.add(state.cortexMesh);
  if (built.hindbrainMesh) rootGroup.add(built.hindbrainMesh);
  repaintCortex();
}

function showNotice(text, isError = false) {
  state.hasValidValues = false;
  state.scores = null;
  state.peakGlobal = -1;
  centerNotice.textContent = text || "";
  centerNotice.classList.toggle("error", !!isError);
  centerNotice.classList.toggle("hidden", !text);
  repaintCortex();
}

function applySourceValues(msg) {
  if (!state.cortexData || state.cortexData.vCount !== EXPECTED_TOTAL_VERTICES) return;
  let arr;
  try {
    arr = decodeB64(msg.valuesF32B64 || "", Float32Array);
  } catch {
    showNotice("皮层估计数组 Base64 解码失败，拒绝绘制。", true);
    return;
  }
  if (arr.length !== EXPECTED_TOTAL_VERTICES) {
    showNotice("皮层顶点数组长度与 fsaverage 不一致，拒绝绘制。", true);
    return;
  }
  let maxVal = 1e-6;
  for (let i = 0; i < arr.length; i++) {
    if (!Number.isFinite(arr[i])) {
      showNotice("皮层估计数组包含非有限数值，拒绝绘制。", true);
      return;
    }
    if (arr[i] > maxVal) maxVal = arr[i];
  }
  state.scores = arr;
  state.maxScore = maxVal;
  state.peakGlobal = (msg.peakHemi === "rh" && Number.isInteger(msg.peakVertexIndex))
    ? EXPECTED_HEMI_VERTICES + msg.peakVertexIndex
    : (Number.isInteger(msg.peakVertexIndex) ? msg.peakVertexIndex : -1);
  state.hasValidValues = true;
  centerNotice.classList.add("hidden");
  repaintCortex();
}

// Mouse orbit / pan / zoom / hover
host.addEventListener("pointerdown", (ev) => {
  if (ev.button !== 0) return;
  camState.dragging = true;
  camState.panning = ev.shiftKey;
  camState.lastX = ev.clientX; camState.lastY = ev.clientY;
  host.classList.add("dragging");
  host.setPointerCapture(ev.pointerId);
});
host.addEventListener("pointermove", (ev) => {
  if (camState.dragging) {
    const dx = ev.clientX - camState.lastX, dy = ev.clientY - camState.lastY;
    camState.lastX = ev.clientX; camState.lastY = ev.clientY;
    if (camState.panning) {
      const right = new THREE.Vector3().subVectors(camera.position, camState.target).cross(camera.up).normalize();
      camState.target.addScaledVector(right, dx * 0.0022).addScaledVector(camera.up, dy * 0.0022);
    } else {
      camState.yaw -= dx * 0.009;
      camState.pitch = Math.max(-1.35, Math.min(1.35, camState.pitch + dy * 0.009));
    }
    tooltip.style.display = "none";
    return;
  }
  if (!state.cortexMesh || !state.hasValidValues || !state.scores) { tooltip.style.display = "none"; return; }
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObject(state.cortexMesh, false);
  if (hits.length === 0) { tooltip.style.display = "none"; return; }
  const vIdx = hits[0].face?.a ?? -1;
  if (vIdx < 0 || vIdx >= EXPECTED_TOTAL_VERTICES) { tooltip.style.display = "none"; return; }
  const hemi = vIdx < EXPECTED_HEMI_VERTICES ? "左半球 (LH)" : "右半球 (RH)";
  const hemiVert = vIdx < EXPECTED_HEMI_VERTICES ? vIdx : vIdx - EXPECTED_HEMI_VERTICES;
  const dk = state.cortexData.atlases?.dk;
  const dkReg = dk ? dk.regionsById.get(dk.regionIds[vIdx]) : null;
  const lobe = state.cortexData.atlases?.lobes;
  const lobeReg = lobe ? lobe.regionsById.get(lobe.regionIds[vIdx]) : null;
  const regionLabel = dkReg && dkReg.code !== "unknown" ? `${lobeReg?.name || ""} · ${dkReg.name}` : (lobeReg?.name || "皮层");
  tooltip.innerHTML = `<div><strong>${hemi} #${hemiVert}</strong></div><div class="sub">${regionLabel}</div><div class="val">sLORETA: ${state.scores[vIdx].toFixed(3)}</div>`;
  tooltip.style.left = `${Math.min(rect.width - 180, ev.clientX - rect.left + 12)}px`;
  tooltip.style.top = `${Math.max(8, ev.clientY - rect.top - 10)}px`;
  tooltip.style.display = "block";
});
const endDrag = () => { camState.dragging = false; host.classList.remove("dragging"); };
host.addEventListener("pointerup", endDrag);
host.addEventListener("pointercancel", endDrag);
host.addEventListener("dblclick", () => { camState.yaw = 1.48; camState.pitch = 0.14; camState.distance = 2.38; camState.target.set(0, -0.02, 0); });
host.addEventListener("wheel", (ev) => {
  ev.preventDefault();
  camState.distance = Math.max(1.25, Math.min(4.2, camState.distance * (1 + Math.sign(ev.deltaY) * 0.08)));
}, { passive: false });

document.getElementById("cmap-select").addEventListener("change", (ev) => { state.colormap = ev.target.value; repaintCortex(); });
document.getElementById("shell-toggle-btn").addEventListener("click", (ev) => {
  state.showShell = !state.showShell;
  ev.currentTarget.classList.toggle("active", state.showShell);
  ev.currentTarget.textContent = state.showShell ? "头壳：开" : "头壳：关";
  applyMaterialAndShellVisibility();
});
document.getElementById("xray-toggle-btn").addEventListener("click", (ev) => {
  state.xrayCortex = !state.xrayCortex;
  ev.currentTarget.classList.toggle("active", state.xrayCortex);
  ev.currentTarget.textContent = state.xrayCortex ? "透视皮层" : "实体皮层";
  applyMaterialAndShellVisibility();
});
document.getElementById("reset-btn").addEventListener("click", () => {
  camState.yaw = 1.48; camState.pitch = 0.14; camState.distance = 2.38; camState.target.set(0, -0.02, 0);
});

window.addEventListener("resize", () => {
  const w = host.clientWidth || 1, h = host.clientHeight || 1;
  camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h);
});

window.chrome?.webview?.addEventListener("message", (ev) => {
  const msg = typeof ev.data === "string" ? JSON.parse(ev.data) : ev.data;
  if (!msg?.type) return;
  if (msg.type === "setScalpModel") loadScalp(msg.model);
  else if (msg.type === "setCortexModel") loadCortex(msg.model);
  else if (msg.type === "setSourceValues") applySourceValues(msg);
  else if (msg.type === "clearState") showNotice(msg.message, !!msg.isError);
  else if (msg.type === "capturePng") {
    updateCamera();
    renderer.render(scene, camera);
    window.chrome?.webview?.postMessage({
      type: "capturedPng",
      requestId: msg.requestId,
      dataUrl: renderer.domElement.toDataURL("image/png"),
    });
  }
});

function animate() {
  requestAnimationFrame(animate);
  updateCamera();
  renderer.render(scene, camera);
}
animate();
window.chrome?.webview?.postMessage({ type: "ready" });
