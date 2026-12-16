/**
 * Maps real fsaverage MNI305 source coordinates into the bundled 0.74mm MNI152 MRI
 * via the standard FreeSurfer MNI305 -> MNI152 affine (no fabricated volumetric blobs).
 */
import { createMriPanel } from "./source_localization_mri_panel.js";
import { gnmToFsaverageRas, fsaverageMni305ToMni152 } from "./source_localization_coordinates.js";

export { gnmToFsaverageRas, fsaverageMni305ToMni152 } from "./source_localization_coordinates.js";
const HEMISPHERE_VERTEX_COUNT = 10242;

export function isValidSourcePeak({ peakHemi, peakVertexIndex, peakPositionMm }) {
  return (peakHemi === "lh" || peakHemi === "rh") &&
    Number.isInteger(peakVertexIndex) && peakVertexIndex >= 0 && peakVertexIndex < HEMISPHERE_VERTEX_COUNT &&
    Array.isArray(peakPositionMm) && peakPositionMm.length === 3 && peakPositionMm.every(Number.isFinite);
}

export function createSourceMriBridge({
  hostEl,
  canvasEl,
  statusEl,
  coordEl,
  topBarEl,
  layoutSelectEl,
  backBtnEl,
  clipBtnEl,
  atlasBtnEl,
  openBtnEl,
  fileInputEl,
  resetBtnEl,
  restoreBtnEl,
  onVisibilityChange,
  createPanel = createMriPanel,
}) {
  let mri = null;
  let visible = false;
  let usingLocalMri = false;
  let lastTarget = null;
  let navigationGeneration = 0;
  if (restoreBtnEl) {
    restoreBtnEl.disabled = true;
    restoreBtnEl.classList.add("hidden");
  }

  function ensureMri() {
    if (mri) return mri;
    mri = createPanel({
      container: hostEl,
      canvas: canvasEl,
      statusEl,
      coordEl,
    });
    return mri;
  }

  function fmtMm(mm) {
    return mm.map((v) => v.toFixed(1)).join(", ");
  }

  function applyCaption(target, mni152Mm) {
    if (!coordEl || !target) return;
    if (usingLocalMri) {
      coordEl.textContent = `本地 MRI（未与模板配准，已停用源点定位）· ${target.label}`;
    } else if (mni152Mm) {
      coordEl.textContent = `标准模板 MNI152 0.74mm（非个体 MRI · FreeSurfer MNI305→MNI152 仿射）· ${target.label} · MNI305 (${fmtMm(target.mni305Mm)}) → MNI152 (${fmtMm(mni152Mm)}) mm`;
    }
  }

  async function openAndLocate(target) {
    const generation = ++navigationGeneration;
    const mni305Mm = target?.mni305Mm;
    const mni152Mm = fsaverageMni305ToMni152(mni305Mm);
    if (!mni152Mm) return false;

    lastTarget = { mni305Mm: [...mni305Mm], label: target.label || "sLORETA 源点" };
    visible = true;
    hostEl.classList.remove("hidden");
    topBarEl.classList.remove("hidden");
    if (onVisibilityChange) onVisibilityChange(true);

    const panel = ensureMri();
    if (usingLocalMri) {
      applyCaption(lastTarget, null);
      return false;
    }
    const located = await panel.jumpToMni152(mni152Mm, lastTarget.label);
    if (generation !== navigationGeneration || !visible) return false;
    if (located) applyCaption(lastTarget, mni152Mm);
    else if (coordEl) coordEl.textContent = `未能定位：${lastTarget.label} · 坐标不在 MNI152 体积内或模板未加载`;
    return located;
  }

  async function syncIfVisible(target) {
    if (!visible) return;
    if (!target) {
      close();
      return;
    }
    if (usingLocalMri) {
      // Retain the newest frame for restore without navigating the unregistered volume.
      lastTarget = { mni305Mm: [...target.mni305Mm], label: target.label };
      applyCaption(lastTarget, null);
      return;
    }
    await openAndLocate(target);
  }

  function close() {
    navigationGeneration++;
    if (!visible && hostEl.classList.contains("hidden")) return;
    visible = false;
    lastTarget = null;
    hostEl.classList.add("hidden");
    topBarEl.classList.add("hidden");
    if (mri) mri.hide();
    if (onVisibilityChange) onVisibilityChange(false);
  }

  function resize() {
    if (visible && mri) mri.resize();
  }

  function captureCanvasDataUrl() {
    if (!visible || !mri || !canvasEl) return null;
    mri.resize();
    return canvasEl.toDataURL("image/png");
  }

  layoutSelectEl?.addEventListener("change", (ev) => {
    if (mri) mri.setLayout(ev.target.value);
  });

  backBtnEl?.addEventListener("click", () => close());

  clipBtnEl?.addEventListener("click", () => {
    if (!mri) return;
    const enabled = mri.toggleClip();
    clipBtnEl.classList.toggle("active", enabled);
    clipBtnEl.textContent = enabled ? "3D 剖切：开" : "3D 剖切：关";
  });

  atlasBtnEl?.addEventListener("click", async () => {
    if (!mri) return;
    const enabled = await mri.toggleAtlas();
    atlasBtnEl.classList.toggle("active", enabled);
    atlasBtnEl.textContent = enabled ? "核团叠加：开" : "核团叠加：关";
  });

  openBtnEl?.addEventListener("click", () => {
    if (fileInputEl) {
      fileInputEl.value = "";
      fileInputEl.click();
    }
  });

  fileInputEl?.addEventListener("change", async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const panel = ensureMri();
    const loaded = await panel.openLocalFile(file);
    if (!loaded) return;
    usingLocalMri = true;
    if (restoreBtnEl) {
      restoreBtnEl.disabled = false;
      restoreBtnEl.classList.remove("hidden");
    }
    if (atlasBtnEl) {
      atlasBtnEl.disabled = true;
      atlasBtnEl.classList.remove("active");
      atlasBtnEl.textContent = "核团叠加：关";
    }
    applyCaption(lastTarget || { label: "源点定位已停用" }, null);
  });

  resetBtnEl?.addEventListener("click", () => {
    if (!mri) return;
    mri.resetView();
  });

  restoreBtnEl?.addEventListener("click", async () => {
    if (!mri || !usingLocalMri || restoreBtnEl.disabled) return;
    const generation = ++navigationGeneration;
    restoreBtnEl.disabled = true;
    try {
      const restored = await mri.restoreTemplate();
      if (!restored) return;
      usingLocalMri = false;
      if (atlasBtnEl) {
        atlasBtnEl.disabled = false;
        atlasBtnEl.classList.remove("active");
        atlasBtnEl.textContent = "核团叠加：关";
      }
      if (generation !== navigationGeneration || !visible) return;
      if (lastTarget) await openAndLocate(lastTarget);
    } finally {
      restoreBtnEl.disabled = !usingLocalMri;
      restoreBtnEl.classList.toggle("hidden", !usingLocalMri);
    }
  });

  return {
    isVisible: () => visible,
    openAndLocate,
    syncIfVisible,
    close,
    resize,
    captureCanvasDataUrl,
  };
}

export function mountSourceMriBridge(onVisibilityChange) {
  const byId = (id) => document.getElementById(id);
  return createSourceMriBridge({
    hostEl: byId("mri-host"),
    canvasEl: byId("mri-canvas"),
    statusEl: byId("mri-status"),
    coordEl: byId("mri-coord-pill"),
    topBarEl: byId("mri-top-bar"),
    layoutSelectEl: byId("mri-layout-select"),
    backBtnEl: byId("mri-back-btn"),
    clipBtnEl: byId("mri-clip-btn"),
    atlasBtnEl: byId("mri-atlas-btn"),
    openBtnEl: byId("mri-open-btn"),
    fileInputEl: byId("mri-file-input"),
    resetBtnEl: byId("mri-reset-btn"),
    restoreBtnEl: byId("mri-template-btn"),
    onVisibilityChange,
  });
}
