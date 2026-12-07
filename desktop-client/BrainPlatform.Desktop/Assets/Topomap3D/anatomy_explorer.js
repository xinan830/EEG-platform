import * as THREE from "./vendor/three.module.min.js";
import { ANATOMY_GROUPS, createAnatomyStructureBrowser } from "./anatomy_structure_browser.js";
import {
  applyRigidExplosions,
  applyStructureColors,
  buildDeepEntries,
  buildHindbrainEntry,
  computeCortexExplodeData,
  filterCortexTriangles,
  filterStructureEntryTriangles,
  highlightCorticalRegion,
} from "./anatomy_mesh_ops.js";
import { appendText, renderPinnedRegionDetails, showAnatomyHoverTooltip } from "./anatomy_hover_details.js";

const DEFAULT_LAYERS = {
  cortex: true, limbic: true, thalamus_bg: true, ventricles_cc: true,
  cerebellum: true, midbrain: true, brainstem: true,
};
const DEEP_GROUPS = new Set(["limbic", "thalamus_bg", "ventricles_cc"]);

/**
 * Interactive Allen Brain Anatomy Explorer:
 * - "解剖透视" drawer scoped strictly to "总体大脑结构 · 277"
 * - 7-group & 277-structure visibility checkboxes, isolation, search, glass opacity, and rigid explosion
 * - Exclusive 6-system solo explorer with concentric explosion & bidirectional highlight
 */
export function createAnatomyExplorer(rootGroup, onSelectionChanged) {
  const state = {
    hemi: "both",
    opacity: 1.0,
    explode: 0.0,
    selectedExplode: 0.0,
    panelOpen: false,
    soloSystem: null,
    hoveredStructureCode: null,
    pinnedStructure: null,
    layers: { ...DEFAULT_LAYERS },
    hiddenRegionIds: new Set(),
    isolatedRegionId: null,
    selectedRegion: null,
  };

  let activeMode = "cortex";
  let cortexMesh = null;
  let cortexDataRef = null;
  let cortexSolidMat = null;
  let basePositions = null;
  let explodeData = null;
  let lhTriCount = 0;
  let hasAllenAnatomy = false;
  let brainVisible = true;
  let lastExplodeKey = "";
  let externalSelected = false;

  const deepGroup = new THREE.Group();
  deepGroup.visible = false;
  rootGroup.add(deepGroup);
  const deepEntries = [];
  const structureEntries = [];
  let structureRegions = [];
  let hindbrainRegions = [];
  let corticalRegions = [];
  let corticalBaseIndices = null;
  let corticalRegionKeys = new Map();
  let regionGroupByCode = new Map();
  let corticalFilterKey = "";

  const allRegionsList = () => [...corticalRegions, ...structureRegions, ...hindbrainRegions];
  const isItemVisible = (r) => !!state.layers[r.group] && !state.hiddenRegionIds.has(r.code)
    && (state.isolatedRegionId === null || state.isolatedRegionId === r.code);
  const isGroupVisible = (gid) => !!state.layers[gid] && allRegionsList().some((r) => r.group === gid && isItemVisible(r));

  function materializeIsolation() {
    if (state.isolatedRegionId === null) return;
    const keepCode = state.isolatedRegionId;
    state.isolatedRegionId = null;
    for (const r of allRegionsList()) {
      if (r.code === keepCode) { state.layers[r.group] = true; state.hiddenRegionIds.delete(r.code); }
      else state.hiddenRegionIds.add(r.code);
    }
  }

  const browser = createAnatomyStructureBrowser({
    onSelect: selectStructure,
    onToggle: toggleStructure,
    onIsolate: isolateStructure,
    isVisible: isItemVisible,
    isGroupVisible,
    toggleGroup: (gid) => {
      const turnOn = !isGroupVisible(gid);
      materializeIsolation();
      state.layers[gid] = turnOn;
      for (const r of allRegionsList()) if (r.group === gid) state.hiddenRegionIds.delete(r.code);
      if (turnOn && DEEP_GROUPS.has(gid) && state.layers.cortex && state.opacity > 0.45) state.opacity = 0.28;
      applyAll(); browser.sync();
    },
  });

  function clearDeepMeshes() {
    for (const e of deepEntries) { deepGroup.remove(e.mesh); e.mesh.geometry.dispose(); e.mesh.material.dispose(); }
    deepEntries.length = 0; structureEntries.length = 0;
  }

  function updateSelectedHighlight() {
    if (activeMode !== "atlas") return;
    const activeCode = state.hoveredStructureCode || state.pinnedStructure?.code || state.selectedRegion?.code || null;
    for (const entry of structureEntries) applyStructureColors(entry, activeCode, state.soloSystem);
    if (!state.soloSystem || state.soloSystem === "whole") highlightCorticalRegion(cortexMesh, cortexDataRef, state.selectedRegion);
  }

  function applyCortexOpacity() {
    if (!cortexSolidMat || !cortexMesh || (state.soloSystem && state.soloSystem !== "whole")) return;
    const isWhole = activeMode === "atlas" && state.soloSystem === "whole" && hasAllenAnatomy;
    const baseOp = isWhole ? state.opacity : 1.0;
    const activeDeep = isWhole && DEEP_GROUPS.has(regionGroupByCode.get(state.hoveredStructureCode || state.pinnedStructure?.code));
    const effOp = activeDeep ? Math.min(baseOp, 0.18) : baseOp;
    const glass = effOp < 0.99;
    cortexSolidMat.transparent = glass;
    cortexSolidMat.opacity = glass ? effOp : 1.0;
    cortexSolidMat.depthWrite = !glass;
    cortexSolidMat.needsUpdate = true;
    cortexMesh.renderOrder = glass ? 3 : 2;
  }

  function applyAll({ forceExplode = false } = {}) {
    if (!cortexMesh) return;
    const allowExplode = activeMode === "atlas" && hasAllenAnatomy;
    const explode = allowExplode ? state.explode : 0.0;
    const selectedExplode = allowExplode && state.selectedRegion ? state.selectedExplode : 0.0;

    for (const entry of structureEntries) filterStructureEntryTriangles(entry, state);
    if (corticalBaseIndices && cortexDataRef?.atlases?.allen) {
      corticalFilterKey = filterCortexTriangles(
        cortexMesh, corticalBaseIndices, cortexDataRef.atlases.allen.regionIds,
        corticalRegionKeys, lhTriCount, state, corticalFilterKey,
      );
      if (activeMode === "atlas" && state.soloSystem === "whole") {
        cortexMesh.visible = brainVisible && (cortexMesh.geometry.getIndex()?.count || 0) > 0;
      }
    }
    applyCortexOpacity();

    const explodeKey = `${activeMode}|${explode}|${selectedExplode}|${state.selectedRegion?.code || ""}|${state.soloSystem || ""}`;
    if (forceExplode || explodeKey !== lastExplodeKey) {
      lastExplodeKey = explodeKey;
      applyRigidExplosions({
        cortexMesh, basePositions, explodeData, cortexData: cortexDataRef,
        structureEntries, deepEntries, explode, selectedExplode,
        selectedRegion: state.selectedRegion, soloSystem: state.soloSystem,
      });
    }
    syncUI();
  }

  function selectStructure(region) {
    state.selectedRegion = region;
    state.pinnedStructure = region?.group === "cortex" ? null : region;
    state.selectedExplode = 0;
    browser.select(region);
    updateSelectedHighlight();
    applyAll();
    onSelectionChanged?.();
  }

  function toggleStructure(region, shouldShow) {
    materializeIsolation();
    if (shouldShow) {
      if (!state.layers[region.group]) {
        for (const r of allRegionsList()) {
          if (r.group === region.group && r.code !== region.code) state.hiddenRegionIds.add(r.code);
        }
        state.layers[region.group] = true;
      }
      state.hiddenRegionIds.delete(region.code);
    } else {
      state.hiddenRegionIds.add(region.code);
    }
    applyAll();
    browser.sync();
  }

  function isolateStructure(region) {
    state.layers[region.group] = true;
    state.isolatedRegionId = region.code;
    state.hiddenRegionIds.clear();
    selectStructure(region);
    browser.sync();
  }

  function syncSliderPair(id, valId, value01, disabled = false) {
    const pct = Math.round(value01 * 100), el = document.getElementById(id), valEl = document.getElementById(valId);
    if (el) { el.value = String(pct); el.disabled = disabled; }
    if (valEl) valEl.textContent = `${pct}%`;
  }

  function syncUI() {
    document.querySelectorAll("#anatomy-hemi .mini-chip").forEach((b) => b.classList.toggle("active", b.dataset.hemi === state.hemi));
    syncSliderPair("anatomy-opacity", "anatomy-opacity-val", state.opacity);
    syncSliderPair("anatomy-explode", "anatomy-explode-val", state.explode);
    const hasSel = !!state.selectedRegion || externalSelected;
    syncSliderPair("anatomy-selected-explode", "anatomy-selected-explode-val", state.selectedExplode, !hasSel);
    syncSliderPair("atlas-explode", "atlas-explode-val", state.explode);
    syncSliderPair("atlas-selected-explode", "atlas-selected-explode-val", state.selectedExplode, !hasSel);
    document.getElementById("atlas-selected-explode-row")?.classList.toggle("hidden", !hasSel);
    const anyLayerOff = Object.values(state.layers).some((v) => !v);
    const isModified = state.hemi !== "both" || state.opacity < 0.99 || state.explode > 0.01 || state.selectedExplode > 0.01
      || anyLayerOff || state.hiddenRegionIds.size > 0 || state.isolatedRegionId !== null;
    document.getElementById("anatomy-btn")?.classList.toggle("active", state.panelOpen || isModified);
  }

  return {
    setCortex(mesh, solidMat, cortexData, cortexPayload, mapPoint) {
      cortexMesh = mesh;
      cortexDataRef = cortexData;
      cortexSolidMat = solidMat;
      hasAllenAnatomy = !!cortexPayload.hindbrain && !!cortexPayload.deep_structures;
      basePositions = new Float32Array(cortexData.normVerts);
      explodeData = computeCortexExplodeData(cortexData.normVerts, cortexData);
      lhTriCount = cortexPayload.lh_triangle_count || 0;
      lastExplodeKey = "";
      state.selectedRegion = null;
      state.pinnedStructure = null;
      state.hoveredStructureCode = null;
      state.selectedExplode = 0;

      clearDeepMeshes();
      const builtDeep = buildDeepEntries(cortexPayload.deep_structures, mapPoint, state.layers, deepGroup);
      deepEntries.push(...builtDeep.deepEntries);
      structureEntries.push(...builtDeep.deepEntries);
      structureRegions = builtDeep.regions;

      const hbMesh = cortexMesh?.userData?.hindbrainMesh;
      if (hbMesh && cortexPayload.hindbrain) {
        structureEntries.push(buildHindbrainEntry(hbMesh, cortexPayload.hindbrain));
        hindbrainRegions = cortexPayload.hindbrain.regions || [];
      } else {
        hindbrainRegions = [];
      }

      corticalRegions = (cortexData.atlases?.allen?.regions || []).filter((r) => r.id > 0)
        .map((r) => ({ ...r, group: "cortex", group_name: `皮层脑回 · ${r.lobe}`, anatomy_atlas: "allen" }));
      corticalBaseIndices = new Uint32Array(cortexMesh.geometry.getIndex().array);
      corticalRegionKeys = new Map(corticalRegions.map((r) => [r.id, r.code]));
      regionGroupByCode = new Map([...structureRegions, ...hindbrainRegions].map((r) => [r.code, r.group]));
      corticalFilterKey = "";
      browser.render(allRegionsList());
      updateSelectedHighlight();
      applyAll({ forceExplode: true });
    },

    getSoloSystemOptions() {
      const all = [...structureRegions, ...hindbrainRegions];
      return ANATOMY_GROUPS.filter(([id]) => id !== "cortex").map(([id, name]) => ({
        value: `sys:${id}`, id, name, count: all.filter((r) => r.group === id).length,
      }));
    },

    setSoloSystem(groupIdOrNull) {
      const next = groupIdOrNull || null;
      if (state.soloSystem === next) return;
      state.soloSystem = next;
      if (next !== "whole") state.panelOpen = false;
      state.hoveredStructureCode = null;
      state.pinnedStructure = null;
      state.selectedRegion = null;
      state.selectedExplode = 0;
      lastExplodeKey = "";
      browser.select(null);
      updateSelectedHighlight();
      applyAll({ forceExplode: true });
      browser.sync();
    },

    getSoloSystemAtlas(groupId) {
      const grpName = ANATOMY_GROUPS.find(([id]) => id === groupId)?.[1] || groupId;
      const regions = [...structureRegions, ...hindbrainRegions].filter((r) => r.group === groupId);
      return { id: `sys:${groupId}`, name: `${grpName} · ${regions.length}`, regions };
    },

    getTotalStructureCount: () => corticalRegions.length + structureRegions.length + hindbrainRegions.length,
    getWholeBrainAtlas: () => ({ id: "whole", name: `总体大脑结构 · ${allRegionsList().length}`, regions: allRegionsList() }),

    setHoveredStructure(codeOrNull) {
      const next = codeOrNull || null;
      if (state.hoveredStructureCode === next) return;
      state.hoveredStructureCode = next;
      updateSelectedHighlight();
      if (activeMode === "atlas" && state.soloSystem === "whole") applyCortexOpacity();
    },

    togglePinnedStructure(region) {
      const unpin = !region || state.pinnedStructure?.code === region.code;
      state.pinnedStructure = unpin ? null : region;
      if (!unpin || state.selectedRegion?.group !== "cortex") {
        state.selectedRegion = unpin ? null : region;
        state.selectedExplode = 0;
        browser.select(state.selectedRegion);
      }
      updateSelectedHighlight();
      applyAll();
      return state.pinnedStructure;
    },

    getPinnedStructure: () => state.pinnedStructure,
    isPanelOpen: () => state.panelOpen,
    getExplosionState: () => ({ explode: state.explode, selectedExplode: state.selectedExplode }),
    setExternalSelected(flag) { externalSelected = !!flag; if (!externalSelected) state.selectedExplode = 0; syncUI(); },

    selectCorticalRegionById(atlasId, regionId) {
      state.selectedRegion = atlasId === "allen" && regionId > 0 ? (corticalRegions.find((r) => r.id === regionId) || null) : null;
      state.selectedExplode = 0;
      browser.select(state.selectedRegion);
      applyAll();
    },

    applyVisibility(showBrain, mode, hasAllen) {
      const prevMode = activeMode;
      activeMode = mode;
      brainVisible = showBrain;
      const isWhole = hasAllen && showBrain && mode === "atlas" && state.soloSystem === "whole";
      const isSoloSub = hasAllen && showBrain && mode === "atlas" && !!state.soloSystem && state.soloSystem !== "whole";
      if (!isWhole) state.panelOpen = false;
      deepGroup.visible = isWhole || isSoloSub;
      if (cortexMesh) cortexMesh.visible = showBrain && !isSoloSub && (!isWhole || (cortexMesh.geometry.getIndex()?.count || 0) > 0);
      const hb = cortexMesh?.userData?.hindbrainMesh;
      if (hb) hb.visible = showBrain && (hb.geometry.getIndex()?.count || 0) > 0;
      document.getElementById("anatomy-btn")?.classList.toggle("hidden", !isWhole);
      document.getElementById("anatomy-panel")?.classList.toggle("hidden", !isWhole || !state.panelOpen);
      if (prevMode !== activeMode) applyAll({ forceExplode: true });
    },

    hasVisibleDeep: () => (deepGroup.visible && deepEntries.some((e) => e.mesh.visible)) || !!cortexMesh?.userData?.hindbrainMesh?.visible,

    pickDeep(raycaster) {
      const targets = structureEntries.filter((e) => e.mesh.visible).map((e) => e.mesh);
      if (targets.length === 0) return null;
      const hits = raycaster.intersectObjects(targets, false);
      if (hits.length === 0 || !hits[0].face) return null;
      const entry = structureEntries.find((e) => e.mesh === hits[0].object);
      return entry?.regionsById?.get(entry?.regionIds?.[hits[0].face.a] ?? 0) || null;
    },

    selectStructureAt(raycaster) {
      const region = this.pickDeep(raycaster);
      if (!region) return null;
      if (state.soloSystem) return this.togglePinnedStructure(region);
      selectStructure(region);
      return region;
    },

    updateSelectedHighlight,

    showHover(tooltip, ev, rect, cMesh, cData, atlasId, hoveredId, raycaster, elecs, scaleInfo, onCorticalHoverChanged) {
      showAnatomyHoverTooltip({
        tooltip, ev, rect, cortexMesh: cMesh, cortexData: cData, atlasId,
        soloSystem: state.soloSystem, hoveredId, raycaster, elecs, scaleInfo,
        hasVisibleDeep: () => this.hasVisibleDeep(),
        pickDeep: (rc) => this.pickDeep(rc),
        onCorticalHoverChanged,
        onStructureHoverChanged: (code) => this.setHoveredStructure(code),
      });
    },

    updatePinnedRegionDetails(atlas, regionId, cortexData, electrodes, scaleInfo, windowText, hasRealField) {
      renderPinnedRegionDetails({
        panel: document.getElementById("atlas-region-detail"),
        atlas, regionId, cortexData, electrodes, scaleInfo, windowText, hasRealField,
        soloSystem: state.soloSystem, soloStructure: state.pinnedStructure,
      });
    },

    bindUI(onChanged) {
      document.getElementById("anatomy-btn")?.addEventListener("click", () => { state.panelOpen = !state.panelOpen; syncUI(); onChanged?.(); });
      document.querySelectorAll("#anatomy-hemi .mini-chip").forEach((b) => b.addEventListener("click", () => { state.hemi = b.dataset.hemi; applyAll(); onChanged?.(); }));
      document.getElementById("anatomy-opacity")?.addEventListener("input", (ev) => { state.opacity = Math.max(0.12, Math.min(1.0, Number(ev.target.value) / 100)); applyAll(); });
      const onExplode = (ev) => { state.explode = Math.max(0, Math.min(1, Number(ev.target.value) / 100)); applyAll(); onChanged?.(); };
      const onSelExplode = (ev) => { state.selectedExplode = (state.selectedRegion || externalSelected) ? Math.max(0, Math.min(1, Number(ev.target.value) / 100)) : 0; applyAll(); onChanged?.(); };
      document.getElementById("anatomy-explode")?.addEventListener("input", onExplode);
      document.getElementById("atlas-explode")?.addEventListener("input", onExplode);
      document.getElementById("anatomy-selected-explode")?.addEventListener("input", onSelExplode);
      document.getElementById("atlas-selected-explode")?.addEventListener("input", onSelExplode);
      document.getElementById("anatomy-reset-btn")?.addEventListener("click", () => {
        Object.assign(state, { hemi: "both", opacity: 1.0, explode: 0.0, selectedExplode: 0, isolatedRegionId: null, selectedRegion: null, pinnedStructure: null, hoveredStructureCode: null });
        state.layers = { ...DEFAULT_LAYERS };
        state.hiddenRegionIds.clear();
        browser.select(null);
        updateSelectedHighlight();
        const detail = document.getElementById("anatomy-structure-detail");
        if (detail) { detail.replaceChildren(); appendText(detail, "atlas-detail-empty", "选择结构查看来源标签与科普说明"); }
        browser.clearSearch();
        onSelectionChanged?.();
        applyAll({ forceExplode: true });
        browser.sync();
        onChanged?.();
      });
      syncUI();
    },
  };
}
