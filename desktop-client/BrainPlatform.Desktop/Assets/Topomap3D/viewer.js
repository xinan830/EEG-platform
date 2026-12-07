import * as THREE from "./vendor/three.module.min.js";
import { COLORMAPS, COLORMAP_ORDER, PRESETS, evalColormap, srgbToLinear } from "./colormaps.js";
import { applyCortexMaterialMode, buildCortexMesh, buildScalpMeshes, disposeCortexMesh } from "./scalp_cortex_meshes.js";
import { createAnatomyExplorer } from "./anatomy_explorer.js";
import { renderAtlasLegendList, syncAtlasSystemsDropdown } from "./anatomy_hover_details.js";
import { createSurfaceRecolorer } from "./surface_recolor.js";
import { createCameraAndElectrodeRig } from "./camera_labels.js";
import { createConnectomeLayer } from "./connectome_layer.js";
import { createSourceLayer } from "./source_layer.js";
import { createTractographyLayer } from "./tractography_layer.js";
import { createMriPanel } from "./mri_panel.js";
import { createDkCortexLayer } from "./dk_cortex_layer.js";

const state = {
  mode: "cortex",          // "cortex" | "atlas" | "scalp" | "connectome" | "source" | "tractography" | "mri" | "electrodes"
  atlasId: "whole",
  colormap: "turbo",
  presetIndex: 0,
  isRealField: false,
  isPreviewHeatmap: false,
  windowText: null,
  enableLabModes: false,
  hideInternalModeTabs: false,
  showDimSwitcher: false,
  mriJumpFromSource: false,
  scalpData: null,
  cortexData: null,
  cortexModelId: null,
  hoveredRegionId: -1,
  pinnedRegionId: -1,
  hoveredDipole: null,
  connectomeData: null,
  hostControlsConnectome: false,
  scaleInfo: { unit: "示意强度", minText: "0.0 低", midText: "0.5 中", maxText: "1.0 高" },
};

// --- Three.js Scene & Lighting ---
const host = document.getElementById("canvas-host");
const labelsLayer = document.getElementById("labels-layer");
const centerStatus = document.getElementById("center-status");
const tooltip = document.getElementById("region-tooltip");

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(host.clientWidth || 600, host.clientHeight || 500);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
host.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(36, (host.clientWidth || 600) / Math.max(1, host.clientHeight || 500), 0.05, 30);

scene.add(new THREE.HemisphereLight(0xffffff, 0xd8e2ee, 1.18));
const keyLight = new THREE.DirectionalLight(0xffffff, 1.12); keyLight.position.set(1.6, 2.4, 2.2); scene.add(keyLight);
const fillLight = new THREE.DirectionalLight(0xe6f0fa, 0.58); fillLight.position.set(-2.2, 0.8, 1.5); scene.add(fillLight);
const rimLight = new THREE.DirectionalLight(0xffffff, 0.48); rimLight.position.set(0.0, 1.5, -2.5); scene.add(rimLight);

const rootGroup = new THREE.Group();
scene.add(rootGroup);
const anatomy = createAnatomyExplorer(rootGroup, () => recolorActiveSurfaces());
anatomy.bindUI(() => applyModeVisibility());

const recolorer = createSurfaceRecolorer();
const rig = createCameraAndElectrodeRig({ camera, host, labelsLayer, rootGroup });
const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();

let scalpOpaqueMesh = null;
let scalpDepthMesh = null;
let scalpFrostedMesh = null;
let cortexMesh = null;
let cortexSolidMaterial = null;
let connectomeLayer = null;
let sourceLayer = null;
let tractographyLayer = null;
let dkLayer = null;
let renderedAtlasKey = "";
let wasDkMode = false;

const mriPanel = createMriPanel({
  container: document.getElementById("mri-host"),
  canvas: document.getElementById("mri-canvas"),
  statusEl: document.getElementById("mri-status"),
  coordEl: document.getElementById("mri-coord-pill"),
});

const ensureConnectomeLayer = () => (connectomeLayer ??= createConnectomeLayer({ rootGroup, evalColormap, srgbToLinear }));
const ensureSourceLayer = () => (sourceLayer ??= createSourceLayer({ rootGroup, evalColormap, srgbToLinear }));
const ensureTractographyLayer = () => (tractographyLayer ??= createTractographyLayer({ rootGroup, srgbToLinear }));
const ensureDkLayer = () => (dkLayer ??= createDkCortexLayer(rootGroup, centerStatus));
const isDkMode = () => state.mode === "atlas" && state.atlasId === "dk";

function frameDkCortex() {
  const mesh = dkLayer?.getMesh();
  if (!mesh) return;
  mesh.geometry.computeBoundingSphere();
  const { center, radius } = mesh.geometry.boundingSphere;
  const verticalHalfFov = THREE.MathUtils.degToRad(camera.fov / 2);
  const horizontalHalfFov = Math.atan(Math.tan(verticalHalfFov) * camera.aspect);
  const distance = radius / Math.sin(Math.min(verticalHalfFov, horizontalHalfFov)) * 1.5;
  rig.startCameraAnim(0.50, 0.24, distance, center);
}

function updateSourceBarUI() {
  const d = sourceLayer?.getSelectedDipole();
  const el = document.getElementById("source-info-text");
  if (!d) { el.textContent = "等待皮层加载..."; return; }
  el.textContent = `${d.id} ${d.name.replace(/^[^·]+·\s*/, "")} · MNI (${d.mni[0]}, ${d.mni[1]}, ${d.mni[2]}) mm · ${d.strength.toFixed(0)} nA·m · GOF ${d.gof.toFixed(1)}%`;
}

function updateTractBarUI(stats) {
  const s = stats || tractographyLayer?.getStats() || { shown: 0, total: 0 };
  document.getElementById("tract-count").textContent = `显示 ${s.shown} / ${s.total} 条纤维`;
  const custom = !!tractographyLayer?.isCustomLoaded();
  document.getElementById("tract-reset-file-btn").classList.toggle("hidden", state.mode !== "tractography" || !custom);
  document.getElementById("tract-bundle-select").classList.toggle("hidden", state.mode !== "tractography" || custom);
}

function activeSoloSystem() {
  if (state.mode !== "atlas") return null;
  return state.atlasId === "whole" ? "whole" : (state.atlasId.startsWith("sys:") ? state.atlasId.slice(4) : null);
}

function switchMode(nextMode, { notifyHost = true } = {}) {
  if (!nextMode) return;
  if (nextMode !== "mri") state.mriJumpFromSource = false;
  state.mode = nextMode;
  state.hoveredRegionId = -1;
  state.pinnedRegionId = -1;
  state.hoveredDipole = null;
  anatomy.setSoloSystem(activeSoloSystem());
  if (nextMode === "source" && cortexMesh) {
    const p = ensureSourceLayer().getPreset();
    rig.startCameraAnim(p.yaw, p.pitch);
  } else if (nextMode === "tractography") {
    rig.startCameraAnim(0.68, 0.24);
  }
  applyModeVisibility();
  recolorActiveSurfaces();
  if (notifyHost) window.chrome?.webview?.postMessage({ type: "modeChanged", mode: state.mode });
}

async function jumpSourceToMri(dipole) {
  if (!dipole) return;
  state.mriJumpFromSource = true;
  state.mode = "mri";
  tooltip.style.display = "none";
  applyModeVisibility();
  window.chrome?.webview?.postMessage({ type: "modeChanged", mode: "mri" });
  await mriPanel.jumpToMni(dipole.mni, `${dipole.id} ${dipole.name.replace(/^[^·]+·\s*/, "")}`);
}

function updateConnectomeStatusUI(stats) {
  const s = stats || connectomeLayer?.getStats() || { shown: 0, total: 0 };
  const mappingWarning = s.unmappedChannels?.length
    ? ` · ${s.unmappedChannels.length} 个通道无坐标（${s.unmappedChannels.slice(0, 4).join("、")}${s.unmappedChannels.length > 4 ? "…" : ""}），未映射 ${s.unmappedEdges} 条连接`
    : "";
  document.getElementById("connectome-edge-count").textContent = state.hostControlsConnectome && !state.connectomeData
    ? "暂无功能连接数据"
    : `${state.connectomeData ? "电极级连接 · 皮层表面投影 · " : "示意 · "}显示 ${s.shown} / ${s.total} 条连边${mappingWarning}`;
}

function loadScalp(payload) {
  for (const m of [scalpOpaqueMesh, scalpDepthMesh, scalpFrostedMesh]) {
    if (m) { rootGroup.remove(m); m.geometry.dispose(); }
  }
  const built = buildScalpMeshes(payload);
  scalpOpaqueMesh = built.opaqueMesh; scalpDepthMesh = built.depthMesh; scalpFrostedMesh = built.frostedMesh;
  rootGroup.add(scalpOpaqueMesh, scalpDepthMesh, scalpFrostedMesh);
  state.scalpData = built.scalpData;
  recolorer.invalidateAll(); rig.resetLayoutKey();
  centerStatus.classList.add("hidden");
  applyModeVisibility();
}

function loadCortex(cortexPayload) {
  if (!state.scalpData || !cortexPayload) return;
  if (cortexMesh) {
    if (cortexMesh.userData?.hindbrainMesh) rootGroup.remove(cortexMesh.userData.hindbrainMesh);
    rootGroup.remove(cortexMesh);
    disposeCortexMesh(cortexMesh);
  }

  const built = buildCortexMesh(cortexPayload, state.scalpData.mapPoint);
  cortexMesh = built.mesh;
  cortexSolidMaterial = built.solidMaterial;
  rootGroup.add(cortexMesh);
  if (built.hindbrainMesh) rootGroup.add(built.hindbrainMesh);

  state.cortexData = built.cortexData;
  state.cortexModelId = cortexPayload.model_id === "fsaverage-ico5-pial-gnm" ? "fsaverage" : "allen";
  anatomy.setCortex(cortexMesh, cortexSolidMaterial, state.cortexData, cortexPayload, state.scalpData.mapPoint);
  syncAtlasSystemsDropdown("atlas-select", state.cortexModelId === "allen", anatomy.getSoloSystemOptions(), anatomy.getTotalStructureCount(), state);
  anatomy.setSoloSystem(activeSoloSystem());
  recolorer.invalidateCortex();
  renderedAtlasKey = "";
  recolorActiveSurfaces();
  applyModeVisibility();
}

function recolorActiveSurfaces() {
  if (state.mode === "mri") return;
  const elecs = rig.getElectrodes(), key = rig.getLayoutKey();
  if (state.mode === "cortex" && cortexMesh) recolorer.recolorCortexHeatmap(cortexMesh, state.cortexData, elecs, key, state.colormap);
  else if (state.mode === "atlas") {
    if (isDkMode()) dkLayer?.recolor(state.hoveredRegionId, state.pinnedRegionId);
    else if (cortexMesh) {
      const solo = activeSoloSystem();
      if (!solo || solo === "whole") recolorer.recolorCortexAtlas(cortexMesh, state.cortexData, state.atlasId === "lobes" ? "lobes" : "allen", state.hoveredRegionId, state.pinnedRegionId);
    }
  } else if (state.mode === "connectome") {
    const layer = ensureConnectomeLayer(); layer.setColormap(state.colormap);
    updateConnectomeStatusUI(layer.setElectrodes(elecs, state.cortexData?.normVerts, state.connectomeData ?? (state.hostControlsConnectome ? { edges: [] } : null)));
  } else if (state.mode === "source" && cortexMesh) {
    const layer = ensureSourceLayer(); layer.setColormap(state.colormap); layer.update(cortexMesh, state.cortexData); updateSourceBarUI();
  } else if (state.mode === "tractography") {
    updateTractBarUI(ensureTractographyLayer().ensureDemoBuilt(state.cortexData?.normVerts));
  } else {
    recolorer.recolorScalpSurface(scalpOpaqueMesh, state.scalpData, elecs, key, state.mode, state.colormap);
  }
  anatomy.updateSelectedHighlight();
}

function applyModeVisibility() {
  const hasCortex = !!cortexMesh;
  const isMri = state.mode === "mri";
  const isConnectome = state.mode === "connectome";
  const isSource = state.mode === "source";
  const isTract = state.mode === "tractography";
  const dkMode = isDkMode();
  if (dkMode && !wasDkMode && dkLayer?.isLoaded()) frameDkCortex();
  else if (!dkMode && wasDkMode) rig.resetCamera();
  wasDkMode = dkMode;
  const showFrostedShell = !isMri && (state.mode === "cortex" || state.mode === "atlas" || isConnectome || isSource || isTract) && hasCortex;
  const showScalpShell = showFrostedShell && !isDkMode();

  if (isMri) mriPanel.show(); else mriPanel.hide();

  labelsLayer.classList.toggle("hidden", isMri || isSource || isTract || isDkMode());
  if (scalpOpaqueMesh) scalpOpaqueMesh.visible = !isMri && !isDkMode() && !showScalpShell;
  if (scalpDepthMesh) scalpDepthMesh.visible = showScalpShell;
  if (scalpFrostedMesh) scalpFrostedMesh.visible = showScalpShell;
  if (isDkMode() && state.scalpData && !dkLayer?.isLoaded()) ensureDkLayer().request();
  const dkActive = isDkMode() && !!dkLayer?.isLoaded();
  dkLayer?.setVisible(showFrostedShell && dkActive);
  dkLayer?.showStatus(isDkMode());
  if (dkActive) { const ex = anatomy.getExplosionState(); dkLayer.setExplosion(ex.explode, ex.selectedExplode, state.pinnedRegionId); }
  if (cortexMesh) {
    cortexMesh.visible = showFrostedShell && !isDkMode();
    if (cortexMesh.userData?.hindbrainMesh) cortexMesh.userData.hindbrainMesh.visible = cortexMesh.visible;
    const ghostMat = isConnectome ? ensureConnectomeLayer().ghostCortexMaterial : isTract ? ensureTractographyLayer().ghostCortexMaterial : null;
    applyCortexMaterialMode(cortexMesh, cortexSolidMaterial, state.mode, ghostMat, isSource ? ensureSourceLayer().sourceCortexMaterial : null);
  }
  rig.electrodeGroup.visible = !isMri && !isConnectome && !isSource && !isTract && !isDkMode();
  if (isConnectome) ensureConnectomeLayer().setVisible(true); else connectomeLayer?.setVisible(false);
  if (isSource) ensureSourceLayer().setVisible(true); else sourceLayer?.setVisible(false);
  if (isTract) ensureTractographyLayer().setVisible(true); else tractographyLayer?.setVisible(false);
  anatomy.applyVisibility(showFrostedShell && !isDkMode(), state.mode, state.cortexModelId === "allen");

  document.querySelectorAll("#mode-group .seg-btn").forEach((btn) => btn.classList.toggle("active", btn.dataset.mode === state.mode));
  const showHeatUi = !isMri && (state.mode === "cortex" || state.mode === "scalp" || isConnectome || isSource);
  for (const [id, hide] of [
    ["mode-connectome-btn", !state.enableLabModes], ["mode-source-btn", !state.enableLabModes],
    ["mode-tract-btn", !state.enableLabModes], ["mode-mri-btn", !state.enableLabModes],
    ["mode-group", state.mode === "electrodes" || state.hideInternalModeTabs],
    ["atlas-select", state.mode !== "atlas"], ["atlas-card", state.mode !== "atlas" || anatomy.isPanelOpen()],
    ["atlas-explode-box", state.mode !== "atlas" || state.cortexModelId !== "allen"],
    ["connectome-threshold-label", state.hostControlsConnectome], ["connectome-threshold", state.hostControlsConnectome], ["connectome-threshold-val", state.hostControlsConnectome],
    ["connectome-bar", !isConnectome], ["source-bar", !isSource], ["source-mri-btn", !isSource],
    ["tract-bar", !isTract], ["tract-open-btn", !isTract],
    ["tract-bundle-select", !isTract || !!tractographyLayer?.isCustomLoaded()],
    ["tract-reset-file-btn", !isTract || !tractographyLayer?.isCustomLoaded()],
    ["mri-layout-select", !isMri], ["mri-back-source-btn", !isMri || !state.mriJumpFromSource],
    ["mri-clip-btn", !isMri], ["mri-atlas-btn", !isMri], ["mri-open-btn", !isMri],
    ["hint-pill", isMri || isConnectome || isSource || isTract], ["mri-coord-pill", !isMri],
    ["colorbar-card", !showHeatUi || anatomy.isPanelOpen()], ["colormap-btn", !showHeatUi],
    ["preset-btn", isConnectome ? (state.hostControlsConnectome || !!state.connectomeData) : !((showHeatUi && !state.isRealField) || isSource)],
  ]) {
    document.getElementById(id)?.classList.toggle("hidden", hide);
  }
  document.getElementById("dim-switcher").style.display = state.showDimSwitcher ? "inline-flex" : "none";

  updateColorbarUI();
  updateAtlasLegendUI();
}

function updateColorbarUI() {
  const cm = COLORMAPS[state.colormap] || COLORMAPS.turbo;
  const isConnectome = state.mode === "connectome";
  const isSource = state.mode === "source";
  document.getElementById("colormap-btn").textContent = `色带：${cm.label}`;
  document.getElementById("preset-btn").textContent = isConnectome
    ? `网络：${ensureConnectomeLayer().getPreset().label}`
    : (isSource ? `场景：${ensureSourceLayer().getPreset().label}` : `分布：${PRESETS[state.presetIndex].label}`);
  const gradStops = [...cm.stops].reverse().map(([p, rgb]) => `rgb(${rgb[0]},${rgb[1]},${rgb[2]}) ${((1 - p) * 100).toFixed(1)}%`).join(", ");
  document.getElementById("colorbar-gradient").style.background = `linear-gradient(to bottom, ${gradStops})`;
  document.getElementById("colorbar-unit").textContent = isConnectome ? (state.connectomeData?.metricLabel || "连接强度") : (isSource ? "sLORETA (nA·m)" : state.scaleInfo.unit);
  document.getElementById("tick-max").textContent = isConnectome ? "1.00" : (isSource ? "100" : state.scaleInfo.maxText);
  document.getElementById("tick-mid").textContent = isConnectome ? (state.connectomeData ? "0.50" : "0.60") : (isSource ? "50" : state.scaleInfo.midText);
  document.getElementById("tick-min").textContent = isConnectome ? (state.connectomeData ? "0.00" : "0.20") : (isSource ? "0" : state.scaleInfo.minText);
}

function updateAtlasLegendUI() {
  if (state.mode !== "atlas") return;
  const soloSys = activeSoloSystem(), isWhole = soloSys === "whole", isSoloSub = !!soloSys && !isWhole, dkOn = isDkMode();
  const pinnedSolo = soloSys ? anatomy.getPinnedStructure() : null;
  const nextKey = `${state.atlasId}|${pinnedSolo?.code || ""}|${state.pinnedRegionId}|${dkOn && dkLayer?.isLoaded() ? "1" : "0"}`;
  const atlas = dkOn ? dkLayer?.getAtlas() : (isWhole ? anatomy.getWholeBrainAtlas() : (isSoloSub ? anatomy.getSoloSystemAtlas(soloSys) : state.cortexData?.atlases?.[state.atlasId]));
  const detailCortex = dkOn ? dkLayer?.getCortexData() : state.cortexData;
  anatomy.updatePinnedRegionDetails(
    atlas, state.pinnedRegionId, detailCortex, rig.getElectrodes(),
    state.scaleInfo, state.windowText, state.isRealField);
  if (nextKey === renderedAtlasKey) return;
  renderedAtlasKey = nextKey;

  renderAtlasLegendList({
    listEl: document.getElementById("atlas-list"),
    titleEl: document.getElementById("atlas-card-title"),
    filterEl: document.getElementById("atlas-filter"),
    lobeChipsEl: document.getElementById("atlas-lobe-chips"),
    atlas, soloSys, pinnedSoloCode: pinnedSolo?.code, pinnedRegionId: state.pinnedRegionId,
    onHover: (r) => {
      if (!r) { state.hoveredRegionId = -1; anatomy.setHoveredStructure(null); recolorActiveSurfaces(); }
      else if (isSoloSub || (isWhole && r.group !== "cortex")) {
        state.hoveredRegionId = -1; recolorActiveSurfaces(); anatomy.setHoveredStructure(r.code);
      } else {
        anatomy.setHoveredStructure(null); state.hoveredRegionId = r.id; recolorActiveSurfaces();
      }
    },
    onClick: (r) => {
      if (isSoloSub || (isWhole && r.group !== "cortex")) {
        state.pinnedRegionId = -1; recolorActiveSurfaces(); anatomy.togglePinnedStructure(r);
      } else {
        anatomy.togglePinnedStructure(null);
        state.pinnedRegionId = state.pinnedRegionId === r.id ? -1 : r.id;
        anatomy.setExternalSelected(dkOn && state.pinnedRegionId > 0);
        if (!dkOn) anatomy.selectCorticalRegionById(state.atlasId === "lobes" ? "lobes" : "allen", state.pinnedRegionId);
        applyModeVisibility(); recolorActiveSurfaces();
      }
      updateAtlasLegendUI();
    },
  });
}

// --- Pointer Interaction ---
const { camCtrl } = rig;

host.addEventListener("pointerdown", (ev) => {
  if (ev.button !== 0) return;
  camCtrl.anim = null; camCtrl.dragging = true; camCtrl.panning = ev.shiftKey;
  camCtrl.lastX = ev.clientX; camCtrl.lastY = ev.clientY; camCtrl.movedPx = 0;
  host.classList.add("dragging");
  host.setPointerCapture(ev.pointerId);
});

host.addEventListener("pointermove", (ev) => {
  if (camCtrl.dragging) {
    const dx = ev.clientX - camCtrl.lastX, dy = ev.clientY - camCtrl.lastY;
    camCtrl.movedPx += Math.hypot(dx, dy);
    camCtrl.lastX = ev.clientX; camCtrl.lastY = ev.clientY;
    if (camCtrl.panning) {
      const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
      const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
      const panScale = camCtrl.distance * 0.0014;
      camCtrl.target.addScaledVector(right, -dx * panScale).addScaledVector(up, dy * panScale);
    } else {
      camCtrl.yaw -= dx * 0.0085;
      camCtrl.pitch = Math.max(-1.35, Math.min(1.35, camCtrl.pitch + dy * 0.0085));
    }
    tooltip.style.display = "none";
    return;
  }

  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;

  const soloSys = activeSoloSystem(), isSoloSub = !!soloSys && soloSys !== "whole", dkActive = isDkMode() && !!dkLayer?.isLoaded();
  const hoverMesh = dkActive ? dkLayer.getMesh() : cortexMesh, hoverData = dkActive ? dkLayer.getCortexData() : state.cortexData;
  if ((state.mode === "atlas" || (state.mode === "cortex" && anatomy.hasVisibleDeep())) && hoverMesh && hoverData) {
    raycaster.setFromCamera(pointerNdc, camera);
    anatomy.showHover(tooltip, ev, rect, hoverMesh, hoverData,
      dkActive ? "dk" : (state.mode === "atlas" && !isSoloSub ? (state.atlasId === "lobes" ? "lobes" : "allen") : null),
      state.hoveredRegionId, raycaster, rig.getElectrodes(), state.scaleInfo,
      (rid) => { state.hoveredRegionId = rid; recolorActiveSurfaces(); });
    return;
  }
  const setTooltip = (info, w) => {
    tooltip.innerHTML = `<div>${info.title}</div><div class="sub">${info.sub}</div>`;
    tooltip.style.display = "block";
    tooltip.style.left = `${Math.min(rect.width - w, ev.clientX - rect.left + 14)}px`;
    tooltip.style.top = `${Math.max(10, ev.clientY - rect.top - 12)}px`;
  };
  if (state.mode === "connectome" && connectomeLayer) {
    raycaster.setFromCamera(pointerNdc, camera);
    const info = connectomeLayer.pickHover(raycaster);
    if (info) setTooltip(info, 170); else tooltip.style.display = "none";
  } else if (state.mode === "source" && sourceLayer) {
    raycaster.setFromCamera(pointerNdc, camera);
    const info = sourceLayer.pickHover(raycaster);
    state.hoveredDipole = info ? info.dipole : null;
    if (info) { setTooltip(info, 240); host.style.cursor = "pointer"; }
    else { tooltip.style.display = "none"; host.style.cursor = "grab"; }
  } else { state.hoveredDipole = null; host.style.cursor = "grab"; tooltip.style.display = "none"; }
});

host.addEventListener("pointerup", (ev) => {
  if (!camCtrl.dragging) return;
  camCtrl.dragging = false;
  host.classList.remove("dragging");
  try { host.releasePointerCapture(ev.pointerId); } catch {}
  const soloSys = activeSoloSystem(), isSoloSub = !!soloSys && soloSys !== "whole";
  const selectDeepAt = (ev) => {
    const rect = renderer.domElement.getBoundingClientRect();
    pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointerNdc, camera);
    return anatomy.selectStructureAt(raycaster);
  };
  if (camCtrl.movedPx < 4 && (isSoloSub || (state.mode === "atlas" && state.hoveredRegionId > 0))) {
    if (isSoloSub) selectDeepAt(ev);
    else {
      anatomy.togglePinnedStructure(null);
      state.pinnedRegionId = state.pinnedRegionId === state.hoveredRegionId ? -1 : state.hoveredRegionId;
      anatomy.setExternalSelected(isDkMode() && state.pinnedRegionId > 0);
      if (!isDkMode()) anatomy.selectCorticalRegionById(state.atlasId === "lobes" ? "lobes" : "allen", state.pinnedRegionId);
      applyModeVisibility(); recolorActiveSurfaces();
    }
    updateAtlasLegendUI();
    document.querySelector("#atlas-list .atlas-item.active")?.scrollIntoView({ block: "nearest" });
  } else if (camCtrl.movedPx < 4 && (state.mode === "cortex" || state.mode === "atlas") && anatomy.hasVisibleDeep()) {
    if (selectDeepAt(ev) && state.mode === "atlas") {
      state.pinnedRegionId = -1; recolorActiveSurfaces(); updateAtlasLegendUI();
      document.querySelector("#atlas-list .atlas-item.active")?.scrollIntoView({ block: "nearest" });
    }
  } else if (camCtrl.movedPx < 4 && state.mode === "source" && state.hoveredDipole) {
    const picked = ensureSourceLayer().selectDipole(state.hoveredDipole.id);
    updateSourceBarUI();
    jumpSourceToMri(picked);
  }
});

host.addEventListener("wheel", (ev) => {
  ev.preventDefault();
  camCtrl.anim = null;
  camCtrl.distance = Math.max(0.75, Math.min(5.2, camCtrl.distance * Math.pow(1.0014, ev.deltaY)));
}, { passive: false });

// --- UI Button Wiring ---
document.querySelectorAll("#mode-group .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchMode(btn.dataset.mode));
});

document.getElementById("atlas-select").addEventListener("change", (ev) => {
  state.atlasId = ev.target.value; state.hoveredRegionId = -1; state.pinnedRegionId = -1; renderedAtlasKey = "";
  if (isDkMode()) dkLayer?.retry();
  anatomy.setExternalSelected(false); anatomy.setSoloSystem(activeSoloSystem());
  applyModeVisibility(); recolorActiveSurfaces();
});
document.getElementById("colormap-btn").addEventListener("click", () => {
  state.colormap = COLORMAP_ORDER[(COLORMAP_ORDER.indexOf(state.colormap) + 1) % COLORMAP_ORDER.length];
  updateColorbarUI(); recolorActiveSurfaces();
});

document.getElementById("preset-btn").addEventListener("click", () => {
  if (state.mode === "connectome") {
    const { preset, stats } = ensureConnectomeLayer().cyclePreset();
    updateColorbarUI();
    updateConnectomeStatusUI(stats);
    rig.startCameraAnim(preset.yaw, preset.pitch);
    return;
  }
  if (state.mode === "source") {
    const preset = ensureSourceLayer().cyclePreset(cortexMesh, state.cortexData);
    updateColorbarUI();
    updateSourceBarUI();
    rig.startCameraAnim(preset.yaw, preset.pitch);
    return;
  }
  state.presetIndex = (state.presetIndex + 1) % PRESETS.length;
  const p = PRESETS[state.presetIndex];
  updateColorbarUI();
  rig.applyPresetValues(p.id);
  recolorActiveSurfaces();
  rig.startCameraAnim(p.yaw, -p.pitch);
});

document.getElementById("source-mri-btn").addEventListener("click", () => {
  jumpSourceToMri(ensureSourceLayer().getSelectedDipole());
});
document.getElementById("source-toggle-dipole").addEventListener("click", (ev) => {
  const layer = ensureSourceLayer();
  const next = !layer.isShowDipoles();
  layer.setShowDipoles(next);
  ev.currentTarget.classList.toggle("active", next);
});
document.getElementById("source-toggle-hotspot").addEventListener("click", (ev) => {
  const layer = ensureSourceLayer();
  const next = !layer.isShowHotspots();
  layer.setShowHotspots(next);
  ev.currentTarget.classList.toggle("active", next);
  layer.update(cortexMesh, state.cortexData);
});

document.getElementById("tract-bundle-select").addEventListener("change", (ev) => {
  updateTractBarUI(ensureTractographyLayer().setBundle(ev.target.value));
});
document.getElementById("tract-opacity").addEventListener("input", (ev) => {
  ensureTractographyLayer().setOpacity(parseFloat(ev.target.value));
});
document.getElementById("tract-open-btn").addEventListener("click", () => document.getElementById("tract-file-input").click());
document.getElementById("tract-file-input").addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0];
  ev.target.value = "";
  if (!file) return;
  try {
    const stats = await ensureTractographyLayer().loadLocalFile(file);
    updateTractBarUI(stats);
  } catch (err) {
    document.getElementById("tract-count").textContent = `加载失败：${err?.message || err}`;
  }
});
document.getElementById("tract-reset-file-btn").addEventListener("click", () => {
  updateTractBarUI(ensureTractographyLayer().clearCustomFile());
});

document.getElementById("mri-back-source-btn").addEventListener("click", () => switchMode("source"));
document.getElementById("connectome-threshold").addEventListener("input", (ev) => {
  if (state.hostControlsConnectome) return;
  const val = parseFloat(ev.target.value);
  document.getElementById("connectome-threshold-val").textContent = val.toFixed(2);
  if (state.mode === "connectome") updateConnectomeStatusUI(ensureConnectomeLayer().setThreshold(val));
});
document.getElementById("mri-layout-select").addEventListener("change", (ev) => mriPanel.setLayout(ev.target.value));
document.getElementById("mri-clip-btn").addEventListener("click", (ev) => {
  const on = mriPanel.toggleClip();
  ev.currentTarget.classList.toggle("active", on);
  ev.currentTarget.textContent = on ? "3D 剖切：开" : "3D 剖切：关";
});
document.getElementById("mri-atlas-btn").addEventListener("click", async (ev) => {
  const btn = ev.currentTarget, on = await mriPanel.toggleAtlas();
  btn.classList.toggle("active", on);
  btn.textContent = on ? "核团叠加：开" : "核团叠加：关";
});
document.getElementById("mri-open-btn").addEventListener("click", () => document.getElementById("mri-file-input").click());
document.getElementById("mri-file-input").addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0]; ev.target.value = "";
  if (!file) return;
  await mriPanel.openLocalFile(file);
  const atlasBtn = document.getElementById("mri-atlas-btn");
  atlasBtn.classList.remove("active"); atlasBtn.textContent = "核团叠加：关";
});

document.getElementById("reset-btn").addEventListener("click", () => {
  if (state.mode === "mri") mriPanel.resetView();
  else if (isDkMode()) frameDkCortex();
  else rig.resetCamera();
});
document.getElementById("btn-2d").addEventListener("click", () => window.chrome?.webview?.postMessage({ type: "switchTo2D" }));

window.addEventListener("resize", () => {
  const w = host.clientWidth || 1, h = host.clientHeight || 1;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
  mriPanel.resize();
});

// --- WPF <-> WebView2 Message Bridge ---
window.chrome?.webview?.addEventListener("message", (ev) => {
  const msg = typeof ev.data === "string" ? JSON.parse(ev.data) : ev.data;
  if (!msg || !msg.type) return;

  if (msg.type === "setScalpModel") {
    loadScalp(msg.model);
  } else if (msg.type === "setCortexModel") {
    loadCortex(msg.model);
  } else if (msg.type === "setCompanionCortexModel" && msg.modelKey === "fsaverage" && state.scalpData && msg.model) {
    const error = ensureDkLayer().load(msg.model, state.scalpData.mapPoint);
    if (error) {
      applyModeVisibility();
    } else {
      renderedAtlasKey = ""; applyModeVisibility(); recolorActiveSurfaces();
      if (isDkMode()) frameDkCortex();
    }
  } else if (msg.type === "cortexModelError" && msg.model === "fsaverage") {
    ensureDkLayer().setError(msg.message);
    applyModeVisibility();
  } else if (msg.type === "setConnectomeData") {
    state.connectomeData = msg.data || null;
    if (Number.isFinite(msg.data?.threshold)) {
      ensureConnectomeLayer().setThreshold(msg.data.threshold);
      document.getElementById("connectome-threshold").value = msg.data.threshold.toFixed(2);
      document.getElementById("connectome-threshold-val").textContent = msg.data.threshold.toFixed(2);
    }
    if (state.mode === "connectome") { applyModeVisibility(); recolorActiveSurfaces(); }
  } else if (msg.type === "setSceneState") {
    state.isRealField = !!msg.isRealField;
    state.isPreviewHeatmap = !!msg.isPreviewHeatmap;
    state.enableLabModes = !!msg.enableLabModes;
    state.hideInternalModeTabs = !!msg.hideInternalModeTabs;
    state.hostControlsConnectome = msg.forcedMode === "connectome" && !state.enableLabModes && !state.isPreviewHeatmap;
    state.showDimSwitcher = !!msg.showDimSwitcher;
    if (msg.forcedMode) state.mode = msg.forcedMode;
    else if (!state.isRealField && !state.isPreviewHeatmap) state.mode = "electrodes";
    else if (state.mode === "electrodes") state.mode = "cortex";
    else if ((state.mode === "connectome" || state.mode === "mri" || state.mode === "source" || state.mode === "tractography") && !state.enableLabModes) state.mode = "cortex";

    if (msg.scaleInfo) state.scaleInfo = msg.scaleInfo;
    state.windowText = typeof msg.windowText === "string" ? msg.windowText : null;
    const winEl = document.getElementById("window-pill");
    if (msg.windowText) { winEl.textContent = msg.windowText; winEl.style.display = "block"; }
    else { winEl.style.display = "none"; }

    const { layoutChanged } = rig.updateElectrodes(msg.electrodes || [], {
      scalpData: state.scalpData,
      isRealField: state.isRealField,
      mode: state.mode,
      presetId: PRESETS[state.presetIndex].id,
      showLabels: msg.showLabels,
    });
    if (layoutChanged) recolorer.invalidateAll();
    anatomy.setSoloSystem(activeSoloSystem());
    applyModeVisibility();
    recolorActiveSurfaces();
  } else if (msg.type === "setMode") {
    switchMode(msg.mode, { notifyHost: false });
  } else if (msg.type === "selectElectrode") {
    rig.selectElectrode(msg.label, state.mode);
  }
});

// --- Render Loop ---
function animate(now) {
  requestAnimationFrame(animate);
  if (state.mode === "mri") return;
  rig.stepFrame(now);
  if (state.mode === "source" && sourceLayer) sourceLayer.stepFrame(now);
  renderer.render(scene, camera);
  rig.projectLabels(
    state.mode === "connectome" && connectomeLayer
      ? (e) => connectomeLayer.getNodeForElectrode(e)
      : null
  );
}

rig.stepFrame(performance.now());
requestAnimationFrame(animate);
window.chrome?.webview?.postMessage({ type: "ready" });
