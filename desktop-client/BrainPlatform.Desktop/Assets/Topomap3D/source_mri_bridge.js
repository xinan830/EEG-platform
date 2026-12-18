/**
 * Maps real fsaverage MNI305 source coordinates into the bundled 0.74mm MNI152 MRI
 * via the standard FreeSurfer MNI305 -> MNI152 affine (no fabricated volumetric blobs).
 */
import { createMriPanel } from "./source_localization_mri_panel.js";
import { createNativeMri } from "./source_native_mri.js";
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
  mode, linkInput, host, quality,
  onVisibilityChange,
  createPanel = createMriPanel,
}) {
  let mri = null;
  let visible = false;
  let usingLocalMri = false;
  let lastTarget = null;
  let navigationGeneration = 0;
  const native = createNativeMri({
    mode, linkInput, host, quality, caption: coordEl, panel: () => mri, current: () => lastTarget,
  });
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
      coordEl.textContent = "本地 MRI（未配准，仅浏览）";
    } else if (mni152Mm) {
      coordEl.textContent = `标准模板 MNI152 0.74mm（非个体 MRI · FreeSurfer MNI305→MNI152 仿射）· ${target.label} · MNI305 (${fmtMm(target.mni305Mm)}) → MNI152 (${fmtMm(mni152Mm)}) mm`;
    }
  }

  async function openAndLocate(target) {
    const generation = ++navigationGeneration;
    const mni305Mm = target?.mni305Mm;
    const mni152Mm = fsaverageMni305ToMni152(mni305Mm);
    if (!mni152Mm) return false;

    lastTarget = { ...target, mni152Mm, mni305Mm: [...mni305Mm], label: target.label || "sLORETA 源点" };
    visible = true;
    hostEl.classList.remove("hidden");
    topBarEl.classList.remove("hidden");
    if (onVisibilityChange) onVisibilityChange(true);

    const panel = ensureMri();
    if (usingLocalMri) {
      panel.resize();
      return native.sync();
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
      lastTarget = { ...target, mni152Mm: fsaverageMni305ToMni152(target.mni305Mm) };
      native.sync();
      return;
    }
    await openAndLocate(target);
  }

  function close() {
    navigationGeneration++;
    if (!visible && hostEl.classList.contains("hidden")) return;
    visible = false;
    native.close();
    lastTarget = null;
    hostEl.classList.add("hidden");
    topBarEl.classList.add("hidden");
    if (mri) mri.hide();
    if (onVisibilityChange) onVisibilityChange(false);
  }

  function resize() {
    if (visible && mri) {
      if (hostEl?.style && topBarEl?.offsetHeight)
        hostEl.style.paddingTop = Math.max(48, topBarEl.offsetHeight + 14) + "px";
      mri.resize();
    }
  }

  function captureCanvasDataUrl() {
    if (!visible || !mri || !canvasEl || usingLocalMri) return null;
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

  function syncVolumeControls() {
    if (layoutSelectEl) layoutSelectEl.value = "multiplanar";
    if (clipBtnEl) {
      clipBtnEl.classList.remove("active");
      clipBtnEl.textContent = "3D 剖切：关";
    }
  }

  fileInputEl?.addEventListener("change", async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const panel = ensureMri();
    const loaded = await panel.openLocalFile(file);
    if (!loaded) return;
    usingLocalMri = true;
    navigationGeneration++;
    syncVolumeControls();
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
    native.replace(file);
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
      native.replace(null);
      syncVolumeControls();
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
    receive: native.receive,
    openAndLocate,
    syncIfVisible,
    close,
    resize,
    captureCanvasDataUrl,
  };
}

export function mountSourceMriBridge(onVisibilityChange) {
  const byId = (id) => document.getElementById(id);
  const bridge = createSourceMriBridge({
    hostEl: byId("mri-host"),
    host: window.chrome?.webview,
    mode: byId("mri-native-mode"),
    quality: byId("mri-quality"),
    linkInput: byId("mri-registration"),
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
  new ResizeObserver(() => bridge.resize()).observe(byId("mri-top-bar"));
  return bridge;
}
