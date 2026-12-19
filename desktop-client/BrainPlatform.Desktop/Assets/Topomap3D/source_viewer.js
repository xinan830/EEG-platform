import * as THREE from "./vendor/three.module.min.js";
import { srgbToLinear } from "./colormaps.js";
import { evalDivergingColor, evalSourceColor01, evalSourceVertexColor } from "./source_color_scale.js";
import { getDisplayIndexForSourceVertex, interpolateIco5ValuesToIco6 } from "./source_display_mapping.js";
import { buildCortexMesh, buildScalpMeshes, decodeB64, disposeCortexMesh, nearestTriangleVertexIndex } from "./scalp_cortex_meshes.js";
import { mountSourceMriBridge, gnmToFsaverageRas, isValidSourcePeak } from "./source_mri_bridge.js";

const REQUIRED_SURFACE_ID = "fsaverage-ico5-pial-gnm";
const REQUIRED_NPZ_SHA256 = "7b5440bcc850a97af630fd21abff091b5fb550a0d315a68c6836199964453828";
const EXPECTED_TOTAL_VERTICES = 20484;
const EXPECTED_HEMI_VERTICES = 10242;

const host = document.getElementById("canvas-host");
const centerNotice = document.getElementById("center-notice");
const tooltip = document.getElementById("vertex-tooltip");
const colorbarCanvas = document.getElementById("colorbar-canvas");
const colorbarCard = document.getElementById("colorbar-card");
const colorbarTitleEl = document.getElementById("colorbar-title");
const sourceTopBar = document.getElementById("source-top-bar");
const bottomStack = document.querySelector(".bottom-left-stack");
const hintPill = document.getElementById("hint-pill");
const mriLocateBtn = document.getElementById("mri-locate-btn");

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true, powerPreference: "high-performance" });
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

const camState = { yaw: 1.48, pitch: 0.14, distance: 2.22, target: new THREE.Vector3(0, -0.02, 0), dragging: false, panning: false, lastX: 0, lastY: 0 };
const state = {
  colormap: "turbo", showShell: true, xrayCortex: true,
  scalpData: null, scalpDepth: null, scalpFrosted: null,
  cortexMesh: null, cortexSolidMat: null, cortexXrayMat: null, cortexData: null,
  peakGroup: null, selectedGroup: null, scores: null, displayScores: null, maxScore: 1e-6, isDiverging: false,
  peakGlobal: -1, peakPositionMm: null, peakValue: null, frameLabel: "",
  colorbarTitle: "sLORETA\n(无量纲)", valueLabel: "sLORETA",
  selectedGlobal: -1, pointerDownX: 0, pointerDownY: 0, hasValidValues: false,
};

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();

function redrawColorbar() {
  const ctx = colorbarCanvas.getContext("2d");
  const w = colorbarCanvas.width, h = colorbarCanvas.height;
  const img = ctx.createImageData(w, h);
  for (let row = 0; row < h; row++) {
    const norm = 1.0 - row / Math.max(1, h - 1);
    const [r, g, b] = state.isDiverging ? evalDivergingColor(norm * 2.0 - 1.0, 1.0) : evalSourceColor01(norm, 1.0, state.colormap);
    const rr = Math.round(r * 255), gg = Math.round(g * 255), bb = Math.round(b * 255);
    for (let col = 0; col < w; col++) {
      const off = (row * w + col) * 4;
      img.data[off] = rr; img.data[off + 1] = gg; img.data[off + 2] = bb; img.data[off + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  if (colorbarTitleEl) colorbarTitleEl.innerText = state.colorbarTitle || "sLORETA\n(无量纲)";
  const mx = state.hasValidValues ? state.maxScore : 1.0;
  document.getElementById("tick-max").textContent = (state.isDiverging ? "+" : "") + mx.toFixed(2);
  document.getElementById("tick-mid").textContent = state.isDiverging ? "0.00" : (mx * 0.5).toFixed(2);
  document.getElementById("tick-min").textContent = state.isDiverging ? `-${mx.toFixed(2)}` : "0.00";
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

function positionSphereMarker(key, idx, radius, coreColor, rimColor, renderOrder) {
  if (!state[key]) {
    const grp = new THREE.Group();
    grp.add(
      new THREE.Mesh(new THREE.SphereGeometry(radius, 20, 16), new THREE.MeshBasicMaterial({ color: coreColor })),
      new THREE.Mesh(new THREE.SphereGeometry(radius * 1.38, 20, 16), new THREE.MeshBasicMaterial({ color: rimColor, side: THREE.BackSide }))
    );
    grp.renderOrder = renderOrder;
    grp.visible = false;
    rootGroup.add(grp);
    state[key] = grp;
  }
  const v = state.cortexData.normVerts;
  state[key].position.set(v[idx * 3], v[idx * 3 + 1], v[idx * 3 + 2]);
}

function describeVertex(vIdx, display = false) {
  const hemiCount = display ? state.cortexData?.atlases?.dk?.regionIds.length / 2 : EXPECTED_HEMI_VERTICES;
  const isRh = vIdx >= hemiCount;
  const hemiVert = isRh ? vIdx - hemiCount : vIdx;
  const atlasSet = display ? state.cortexData?.atlases : state.cortexData?.sourceAtlases;
  const dk = atlasSet?.dk;
  const dkReg = dk ? dk.regionsById.get(dk.regionIds[vIdx]) : null;
  const lobe = atlasSet?.lobes;
  const lobeReg = lobe ? lobe.regionsById.get(lobe.regionIds[vIdx]) : null;
  const regionLabel = dkReg && dkReg.code !== "unknown" ? `${lobeReg?.name || ""} · ${dkReg.name}` : (lobeReg?.name || "皮层");
  return { hemiShort: isRh ? "RH" : "LH", hemiLabel: isRh ? "右半球 (RH)" : "左半球 (LH)", hemiVert, regionLabel };
}

function getActiveMriTarget() {
  if (state.comparison || !state.hasValidValues || !state.cortexData) return null;
  if (state.selectedGlobal >= 0) {
    const mni305Mm = gnmToFsaverageRas(state.cortexData.rawVerts, state.selectedGlobal);
    if (!mni305Mm) return null;
    const d = describeVertex(state.selectedGlobal, true);
    const sc = state.displayScores ? state.displayScores[state.selectedGlobal].toFixed(3) : "--";
    return { ...state.input, mni305Mm, label: `皮层选点 ${d.hemiShort} #${d.hemiVert} (${d.regionLabel}, ${sc})${state.frameLabel ? " · " + state.frameLabel : ""}` };
  }
  if (state.peakGlobal >= 0 && state.peakGlobal < EXPECTED_TOTAL_VERTICES &&
      isValidSourcePeak({ peakHemi: state.peakGlobal >= EXPECTED_HEMI_VERTICES ? "rh" : "lh", peakVertexIndex: state.peakGlobal % EXPECTED_HEMI_VERTICES, peakPositionMm: state.peakPositionMm })) {
    const d = describeVertex(state.peakGlobal);
    const pv = Number.isFinite(state.peakValue) ? state.peakValue.toFixed(3) : state.maxScore.toFixed(3);
    const lbl = state.valueLabel || "sLORETA";
    return { ...state.input, mni305Mm: state.peakPositionMm, label: `${lbl} 峰值 ${d.hemiShort} #${d.hemiVert} (${d.regionLabel}, ${pv})${state.frameLabel ? " · " + state.frameLabel : ""}` };
  }
  return null;
}

function updateMriButtonState() {
  const target = getActiveMriTarget();
  mriLocateBtn.disabled = !target;
  mriLocateBtn.textContent = state.selectedGlobal >= 0 ? "在 MRI 中定位选点 →" : "在 MRI 中定位 →";
  if (state.selectedGlobal >= 0) {
    const d = describeVertex(state.selectedGlobal, true);
    hintPill.textContent = `已选 ${d.hemiShort} #${d.hemiVert} (${d.regionLabel}) · 点「在 MRI 中定位选点 →」（点空白恢复峰值）`;
  } else {
    hintPill.textContent = "标准模板估计，非个体 MRI 定位 · 左键旋转 · 点击皮层选点 · 滚轮缩放";
  }
}

const mriBridge = mountSourceMriBridge((mriOpen) => {
  sourceTopBar.classList.toggle("hidden", mriOpen);
  bottomStack.classList.toggle("hidden", mriOpen);
  tooltip.style.display = "none";
  applyMaterialAndShellVisibility();
});

function applyMaterialAndShellVisibility() {
  const active = !!state.cortexMesh && state.hasValidValues;
  if (state.scalpDepth) state.scalpDepth.visible = state.showShell && !!state.cortexMesh;
  if (state.scalpFrosted) state.scalpFrosted.visible = state.showShell && !!state.cortexMesh;
  if (state.cortexMesh) {
    state.cortexMesh.visible = true;
    state.cortexMesh.material = state.xrayCortex ? state.cortexXrayMat : state.cortexSolidMat;
    if (state.cortexMesh.userData?.hindbrainMesh) state.cortexMesh.userData.hindbrainMesh.visible = true;
  }
  if (state.peakGroup) state.peakGroup.visible = active && state.peakGlobal >= 0;
  if (state.selectedGroup) state.selectedGroup.visible = active && state.selectedGlobal >= 0;
  colorbarCard.style.display = active && !mriBridge.isVisible() ? "block" : "none";
}

function repaintCortex() {
  if (!state.cortexMesh || !state.cortexData) return;
  const colAttr = state.cortexMesh.geometry.getAttribute("color");
  const arr = colAttr.array;
  const sulc = state.cortexData.sulc;
  const n = state.cortexData.vCount;
  for (let i = 0; i < n; i++) {
    const ao = 0.84 + 0.16 * Math.max(-1, Math.min(1, sulc[i] || 0));
    const val = state.hasValidValues && state.displayScores ? state.displayScores[i] : 0;
    const [r, g, b] = evalSourceVertexColor(val, state.maxScore, ao, state.colormap, state.isDiverging);
    arr[i * 3] = srgbToLinear(r); arr[i * 3 + 1] = srgbToLinear(g); arr[i * 3 + 2] = srgbToLinear(b);
  }
  colAttr.needsUpdate = true;

  const peakDisplay = getDisplayIndexForSourceVertex(state.peakGlobal, state.cortexData.displayMapping);
  if (state.hasValidValues && peakDisplay >= 0 && peakDisplay < n)
    positionSphereMarker("peakGroup", peakDisplay, 0.0085, 0xffffff, 0x0f172a, 6);
  if (state.hasValidValues && state.selectedGlobal >= 0 && state.selectedGlobal < n)
    positionSphereMarker("selectedGroup", state.selectedGlobal, 0.0080, 0x0ea5e9, 0xffffff, 7);
  redrawColorbar();
  applyMaterialAndShellVisibility();
}

function loadScalp(payload) {
  if (state.scalpDepth) { rootGroup.remove(state.scalpDepth); state.scalpDepth.geometry.dispose(); }
  if (state.scalpFrosted) { rootGroup.remove(state.scalpFrosted); state.scalpFrosted.geometry.dispose(); }
  const built = buildScalpMeshes(payload);
  state.scalpDepth = built.depthMesh; state.scalpFrosted = built.frostedMesh; state.scalpData = built.scalpData;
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
  let built;
  try { built = buildCortexMesh(payload, state.scalpData.mapPoint); }
  catch (error) { showNotice(error?.message || "皮层网格或 ico-5→ico-6 映射无效，拒绝着色。", true); return; }
  if (state.cortexMesh) {
    if (state.cortexMesh.userData?.hindbrainMesh) rootGroup.remove(state.cortexMesh.userData.hindbrainMesh);
    rootGroup.remove(state.cortexMesh);
    disposeCortexMesh(state.cortexMesh);
  }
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
  state.hasValidValues = false; state.scores = null; state.displayScores = null; state.peakGlobal = -1;
  state.peakPositionMm = null; state.peakValue = null; state.frameLabel = ""; state.selectedGlobal = -1;
  mriBridge.close();
  updateMriButtonState();
  centerNotice.textContent = text || "";
  centerNotice.classList.toggle("error", !!isError);
  centerNotice.classList.toggle("hidden", !text);
  repaintCortex();
}

function applySourceValues(msg) {
  if (!state.cortexData || state.cortexData.sourceVertexCount !== EXPECTED_TOTAL_VERTICES || !state.cortexData.displayMapping) return;
  let arr;
  try { arr = decodeB64(msg.valuesF32B64 || "", Float32Array); }
  catch { showNotice("皮层估计数组 Base64 解码失败，拒绝绘制。", true); return; }
  if (arr.length !== EXPECTED_TOTAL_VERTICES) { showNotice("皮层顶点数组长度与 fsaverage 不一致，拒绝绘制。", true); return; }
  let maxVal = 1e-6;
  for (let i = 0; i < arr.length; i++) {
    if (!Number.isFinite(arr[i])) { showNotice("皮层估计数组包含非有限数值，拒绝绘制。", true); return; }
    const mag = msg.isDiverging ? Math.abs(arr[i]) : arr[i];
    if (mag > maxVal) maxVal = mag;
  }
  const displayScores = interpolateIco5ValuesToIco6(arr, state.cortexData.displayMapping);
  if (!displayScores) { showNotice("ico-5→ico-6 显示插值失败，拒绝着色。", true); return; }
  state.comparison = msg.comparison === true;
  document.body.classList.toggle("comparison", state.comparison);
  state.isDiverging = !!msg.isDiverging;
  state.scores = arr;
  state.displayScores = displayScores;
  state.maxScore = msg.maxAbs > 0 ? msg.maxAbs : maxVal;
  const validPeak = isValidSourcePeak(msg);
  state.peakGlobal = validPeak ? (msg.peakHemi === "rh" ? EXPECTED_HEMI_VERTICES + msg.peakVertexIndex : msg.peakVertexIndex) : -1;
  state.peakPositionMm = validPeak ? msg.peakPositionMm : null;
  state.peakValue = typeof msg.peakValue === "number" ? msg.peakValue : null;
  state.frameLabel = typeof msg.frameLabel === "string" ? msg.frameLabel : "";
  state.input = { snapshot: msg.snapshot, index: msg.index };
  state.colorbarTitle = typeof msg.colorbarTitle === "string" && msg.colorbarTitle ? msg.colorbarTitle : "sLORETA\n(无量纲)";
  state.valueLabel = typeof msg.valueLabel === "string" && msg.valueLabel ? msg.valueLabel : "sLORETA";
  state.selectedGlobal = -1;
  state.hasValidValues = true;
  centerNotice.classList.add("hidden");
  repaintCortex();
  updateMriButtonState();
  if (mriBridge.isVisible()) mriBridge.syncIfVisible(getActiveMriTarget());
}

function raycastCortexVertex(clientX, clientY) {
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObject(state.cortexMesh, false);
  let vIdx = -1;
  if (hits.length > 0 && hits[0].face) {
    const hit = hits[0];
    const point = state.cortexMesh.worldToLocal(hit.point.clone());
    const position = state.cortexMesh.geometry.getAttribute("position");
    vIdx = nearestTriangleVertexIndex(point, position, [hit.face.a, hit.face.b, hit.face.c]);
  }
  return { rect, vIdx: (vIdx >= 0 && vIdx < state.cortexData.vCount) ? vIdx : -1 };
}

// Mouse orbit / pan / zoom / hover
host.addEventListener("pointerdown", (ev) => {
  if (ev.button !== 0 || mriBridge.isVisible()) return;
  camState.dragging = true;
  camState.panning = ev.shiftKey;
  camState.lastX = ev.clientX; camState.lastY = ev.clientY;
  state.pointerDownX = ev.clientX; state.pointerDownY = ev.clientY;
  host.classList.add("dragging");
  host.setPointerCapture(ev.pointerId);
});
host.addEventListener("pointermove", (ev) => {
  if (mriBridge.isVisible()) { tooltip.style.display = "none"; return; }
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
  const { rect, vIdx } = raycastCortexVertex(ev.clientX, ev.clientY);
  if (vIdx < 0) { tooltip.style.display = "none"; return; }
  const d = describeVertex(vIdx, true);
  const lbl = state.valueLabel || "sLORETA";
  tooltip.innerHTML = `<div><strong>${d.hemiLabel} #${d.hemiVert}</strong></div><div class="sub">${d.regionLabel}</div><div class="val">${lbl}: ${state.displayScores[vIdx].toFixed(3)}</div>`;
  tooltip.style.left = `${Math.min(rect.width - 180, ev.clientX - rect.left + 12)}px`;
  tooltip.style.top = `${Math.max(8, ev.clientY - rect.top - 10)}px`;
  tooltip.style.display = "block";
});
const endDrag = (ev) => {
  const wasClick = camState.dragging && !camState.panning && ev?.type === "pointerup" &&
    Math.hypot(ev.clientX - state.pointerDownX, ev.clientY - state.pointerDownY) < 5;
  camState.dragging = false;
  host.classList.remove("dragging");
  if (wasClick && state.cortexMesh && state.hasValidValues && !mriBridge.isVisible()) {
    const { vIdx } = raycastCortexVertex(ev.clientX, ev.clientY);
    state.selectedGlobal = vIdx;
    repaintCortex();
    updateMriButtonState();
  }
};
host.addEventListener("pointerup", endDrag);
host.addEventListener("pointercancel", endDrag);
host.addEventListener("dblclick", () => { camState.yaw = 1.48; camState.pitch = 0.14; camState.distance = 2.22; camState.target.set(0, -0.02, 0); });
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
mriLocateBtn.addEventListener("click", () => {
  const target = getActiveMriTarget();
  if (target) mriBridge.openAndLocate(target);
});
document.getElementById("reset-btn").addEventListener("click", () => {
  camState.yaw = 1.48; camState.pitch = 0.14; camState.distance = 2.22; camState.target.set(0, -0.02, 0);
});

window.addEventListener("resize", () => {
  const w = host.clientWidth || 1, h = host.clientHeight || 1;
  camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h);
  mriBridge.resize();
});

window.chrome?.webview?.addEventListener("message", (ev) => {
  const msg = typeof ev.data === "string" ? JSON.parse(ev.data) : ev.data;
  if (!msg?.type) return;
  if (msg.type === "setScalpModel") loadScalp(msg.model);
  else if (msg.type === "setCortexModel") loadCortex(msg.model);
  else if (msg.type === "setSourceValues") applySourceValues(msg);
  else if (msg.type === "individualResult") mriBridge.receive(msg);
  else if (msg.type === "clearState") showNotice(msg.message, !!msg.isError);
  else if (msg.type === "capturePng") {
    let dataUrl = mriBridge.isVisible() ? mriBridge.captureCanvasDataUrl() : null;
    if (!mriBridge.isVisible()) { updateCamera(); renderer.render(scene, camera); dataUrl = renderer.domElement.toDataURL("image/png"); }
    window.chrome?.webview?.postMessage({ type: "capturedPng", requestId: msg.requestId, dataUrl });
  }
});

function animate() {
  requestAnimationFrame(animate);
  updateCamera();
  renderer.render(scene, camera);
}
animate();
window.chrome?.webview?.postMessage({ type: "ready" });
