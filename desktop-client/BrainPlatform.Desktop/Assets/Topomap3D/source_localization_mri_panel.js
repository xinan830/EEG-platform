/**
 * Lazy-loaded NiiVue MRI viewer module for 3D Source Localization (Axial / Coronal / Sagittal + 3D).
 *
 * Uses the bundled 0.74mm skull-stripped MNI152 T1 template natively in NiiVue.
 * Zero RAM/GPU cost until the user enters MRI localization mode.
 */

import { loadLocalVolume } from "./source_mgh_geometry.js";
import { registrationGrid } from "./source_registration_grid.js";
const TEMPLATE_MRI_URL = "./mri/mni152_t1_1mm.nii.gz";
const TEMPLATE_ATLAS_URL = "./mri/fsaverage_aparc_aseg.mgz";

export function isFractionInsideVolume(frac) {
  return (Array.isArray(frac) || ArrayBuffer.isView(frac)) && frac.length >= 3 && Array.from(frac).slice(0, 3).every(
    (value) => Number.isFinite(value) && value >= 0 && value <= 1,
  );
}

export function createMriPanel({ container, canvas, statusEl, coordEl, onReadyChange, loadNiiVue = () => import("./vendor/niivue.min.js") }) {
  let nv = null;
  let SLICE_TYPE = null;
  let SHOW_RENDER = null;
  let MULTIPLANAR_TYPE = null;
  let initPromise = null;
  let initialized = false;
  let clipEnabled = false;
  let atlasEnabled = false;
  let atlasLoaded = false;
  let isTemplateVolume = false;
  let volumeMutation = Promise.resolve();
  let viewGeneration = 0;
  let jumpGeneration = 0;

  let currentSourceLabel = "模板参考：MNI152 0.74mm 高清标准脑 MRI（非个体扫描）";
  let localVolume = null;
  let templateGrid;
  let atlasVolume = null;

  function serializeVolumeMutation(operation) {
    const result = volumeMutation.then(operation, operation);
    volumeMutation = result.then(() => undefined, () => undefined);
    return result;
  }

  function removeVolume(volume) {
    if (!volume || !nv?.volumes.includes(volume)) return;
    nv.removeVolume(volume);
  }

  function setVolumeOpacity(volume, opacity) {
    const index = volume ? nv?.volumes.indexOf(volume) ?? -1 : -1;
    if (index < 0) return false;
    nv.setOpacity(index, opacity);
    return true;
  }

  function setStatus(text) {
    if (!statusEl) return;
    statusEl.textContent = text || "";
    statusEl.classList.toggle("hidden", !text);
  }

  function updateCoordText(loc) {
    if (!coordEl) return;
    if (!loc || !loc.mm || loc.mm.length < 3) {
      coordEl.textContent = currentSourceLabel;
      return;
    }
    const [x, y, z] = loc.mm;
    coordEl.textContent = `${currentSourceLabel} · RAS (${x.toFixed(1)}, ${y.toFixed(1)}, ${z.toFixed(1)}) mm`;
  }

  async function ensureInitialized() {
    if (initialized) return nv;
    if (initPromise) return initPromise;

    initPromise = (async () => {
      setStatus("正在加载 NiiVue 医学影像引擎与高清 MNI152 T1 MRI...");
      const mod = await loadNiiVue();
      const Niivue = mod.Niivue;
      SLICE_TYPE = mod.SLICE_TYPE;
      SHOW_RENDER = mod.SHOW_RENDER;
      MULTIPLANAR_TYPE = mod.MULTIPLANAR_TYPE;

      nv = new Niivue({
        backColor: [0.05, 0.07, 0.10, 1.0],
        crosshairColor: [0.23, 0.57, 0.98, 0.85],
        crosshairWidth: 0.75,
        clipPlaneColor: [0, 0, 0, 0],
        show3Dcrosshair: true,
        isColorbar: false,
        isOrientCube: true,
        isHighDPI: true,
        multiplanarForceRender: true,
        multiplanarShowRender: SHOW_RENDER.ALWAYS,
        multiplanarLayout: MULTIPLANAR_TYPE.GRID,
        multiplanarPadPixels: 4,
        // All local files must pass through openLocalFileCore so template-coordinate
        // navigation cannot remain enabled after an unregistered volume is loaded.
        dragAndDropEnabled: false,
        onLocationChange: (loc) => updateCoordText(loc),
      });

      await nv.attachToCanvas(canvas);
      nv.setSliceType(SLICE_TYPE.MULTIPLANAR);
      nv.setMultiplanarLayout(MULTIPLANAR_TYPE.GRID);
      nv.setSliceMM(true);
      await nv.loadVolumes([
        {
          url: TEMPLATE_MRI_URL,
          colormap: "gray",
          opacity: 1.0,
        },
      ]);
      localVolume = nv.volumes[0] || null;
      try {
        if (localVolume?.hdr && localVolume.img) templateGrid = registrationGrid(localVolume);
      } catch { templateGrid = null; }
      isTemplateVolume = !!localVolume;

      nv.setVolumeRenderIllumination(0.55);
      applyClipState();
      nv.setRenderAzimuthElevation(125, 18);
      nv.updateGLVolume();

      initialized = true;
      setStatus("");
      updateCoordText(null);
      if (onReadyChange) onReadyChange(true);
      return nv;
    })().catch((err) => {
      initPromise = null;
      setStatus(`MRI 引擎加载失败：${err?.message || err}`);
      throw err;
    });

    return initPromise;
  }

  function applyClipState() {
    if (!nv) return;
    if (clipEnabled) {
      // Clean anterior-superior-left cutaway revealing internal gyri, ventricles & deep nuclei
      nv.setClipPlane([-0.10, 225, 22]);
    } else {
      nv.setClipPlane([2, 0, 0]);
    }
  }

  async function show() {
    container.classList.remove("hidden");
    try {
      await ensureInitialized();
      resize();
    } catch {
      // Status banner already displays the error cleanly
    }
  }

  function hide() {
    viewGeneration++;
    jumpGeneration++;
    container.classList.add("hidden");
  }

  function resize() {
    if (!nv || container.classList.contains("hidden")) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width > 2 && rect.height > 2) {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
      nv.resizeListener();
      nv.drawScene();
    }
  }

  function setLayout(kind) {
    if (!nv || !SLICE_TYPE) return;
    const map = {
      multiplanar: SLICE_TYPE.MULTIPLANAR,
      render: SLICE_TYPE.RENDER,
      axial: SLICE_TYPE.AXIAL,
      coronal: SLICE_TYPE.CORONAL,
      sagittal: SLICE_TYPE.SAGITTAL,
    };
    nv.setSliceType(map[kind] ?? SLICE_TYPE.MULTIPLANAR);
  }

  function toggleClip() {
    clipEnabled = !clipEnabled;
    applyClipState();
    return clipEnabled;
  }

  function toggleAtlas() {
    return serializeVolumeMutation(toggleAtlasCore);
  }

  async function toggleAtlasCore() {
    if (!nv) {
      try { await ensureInitialized(); }
      catch { return false; }
    }
    if (!isTemplateVolume) return false;
    atlasEnabled = !atlasEnabled;
    if (atlasEnabled) {
      if (!atlasLoaded) {
        setStatus("正在叠加 FreeSurfer 皮层与深部核团图谱...");
        try {
          atlasVolume = await nv.addVolumeFromUrl({
            url: TEMPLATE_ATLAS_URL,
            colormap: "freesurfer",
            cal_min: 1,
            cal_max: 2035,
            opacity: 0.45,
          });
          atlasLoaded = true;
        } catch (err) {
          atlasEnabled = false;
          setStatus(`核团图谱加载失败：${err?.message || err}`);
          return false;
        }
        setStatus("");
      } else {
        setVolumeOpacity(atlasVolume, 0.44);
      }
    } else if (atlasLoaded) {
      setVolumeOpacity(atlasVolume, 0.0);
    }
    nv.updateGLVolume();
    return atlasEnabled;
  }

  function openLocalFile(file) {
    const view = viewGeneration;
    jumpGeneration++;
    return serializeVolumeMutation(() => openLocalFileCore(file, view));
  }

  async function openLocalFileCore(file, view) {
    if (!file || view !== viewGeneration) return false;
    if (!/\.(nii(?:\.gz)?|mgz|mgh)$/i.test(file.name || "")) {
      setStatus("仅支持 .nii、.nii.gz、.mgz 或 .mgh MRI 文件。");
      return false;
    }
    try {
      await ensureInitialized();
      if (view !== viewGeneration) return false;
      setStatus(`正在读取本地 MRI：${file.name}...`);
      const volume = await loadLocalVolume(nv, file);
      if (view !== viewGeneration) {
        removeVolume(volume);
        setStatus("");
        return false;
      }
      if (!volume) throw new Error("文件未生成有效影像体积");
      if (atlasVolume) {
        removeVolume(atlasVolume);
        atlasVolume = null;
        atlasLoaded = false;
        atlasEnabled = false;
      }
      if (localVolume) removeVolume(localVolume);
      localVolume = volume;
      isTemplateVolume = false;
      if (!setVolumeOpacity(localVolume, 1.0)) throw new Error("导入的 MRI 体积未保留在 NiiVue 体积列表中");
      nv.setSliceType(SLICE_TYPE.MULTIPLANAR);
      currentSourceLabel = "本地 MRI（未配准，仅浏览）";
      clipEnabled = false;
      resetView();
      setStatus("");
      return true;
    } catch (err) {
      setStatus(view === viewGeneration ? `本地 MRI 加载失败：${err?.message || err}` : "");
      return false;
    }
  }


  async function jumpToMni152(mni152Mm, label) {
    const generation = ++jumpGeneration;
    if (!mni152Mm || mni152Mm.length !== 3 || !mni152Mm.every(Number.isFinite)) return false;
    await volumeMutation;
    if (generation !== jumpGeneration) return false;
    await show();
    if (generation !== jumpGeneration || !nv || !localVolume || !isTemplateVolume) return false;
    const frac = nv.mm2frac(Array.from(mni152Mm));
    if (!isFractionInsideVolume(frac)) {
      setStatus("该坐标超出 MNI152 MRI 体积范围，未移动十字线。");
      return false;
    }
    setStatus("");
    nv.scene.crosshairPos = Array.from(frac).slice(0, 3);
    nv.setCrosshairColor([1.0, 0.36, 0.22, 0.95]);
    nv.drawScene();
    if (coordEl) {
      coordEl.textContent = `已定位源点：${label || "EEG 偶极子"} · MNI152 (${mni152Mm.map((v) => v.toFixed(1)).join(", ")}) mm`;
    }
    return true;
  }

  function restoreTemplate() {
    const view = viewGeneration;
    jumpGeneration++;
    return serializeVolumeMutation(() => restoreTemplateCore(view));
  }

  function resetNative() {
    if (!nv || isTemplateVolume) return;
    currentSourceLabel = "本地 MRI（未配准，仅浏览）";
    setStatus("");
    resetView();
  }

  function jumpNative(mm, label) {
    if (!nv || isTemplateVolume || nv.volumes[0] !== localVolume) return false;
    const frac = Array.isArray(mm) && mm.length === 3 && mm.every(Number.isFinite)
      ? nv.mm2frac([...mm], 0, true) : null;
    if (!isFractionInsideVolume(frac)) {
      resetNative();
      setStatus("该点在个体 MRI 范围外，已复位，未定位。");
      return false;
    }
    setStatus("");
    currentSourceLabel = label.startsWith("配准展示") ? "模板配准展示 · 非个体求解" : "个体重算 · 研究";
    nv.scene.crosshairPos = Array.from(frac).slice(0, 3);
    nv.setCrosshairColor([1, 0.36, 0.22, 0.95]);
    nv.drawScene();
    if (coordEl) coordEl.textContent = label + " · RAS (" + mm.map(x => x.toFixed(1)).join(", ") + ") mm";
    return true;
  }

  async function restoreTemplateCore(view) {
    try {
      await ensureInitialized();
      if (view !== viewGeneration) return false;
      // Add first so a failed template load leaves the currently displayed local MRI intact.
      const template = await nv.addVolumeFromUrl({ url: TEMPLATE_MRI_URL, colormap: "gray", opacity: 1.0 });
      if (view !== viewGeneration) {
        removeVolume(template);
        return false;
      }
      if (!template || !nv.volumes.includes(template)) throw new Error("标准 MRI 未加入 NiiVue 体积列表");
      removeVolume(atlasVolume);
      removeVolume(localVolume);
      atlasVolume = null;
      atlasLoaded = false;
      atlasEnabled = false;
      localVolume = template;
      isTemplateVolume = true;
      currentSourceLabel = "模板参考：MNI152 0.74mm 高清标准脑 MRI（非个体扫描）";
      nv.setSliceType(SLICE_TYPE.MULTIPLANAR);
      clipEnabled = false;
      resetView();
      nv.updateGLVolume();
      setStatus("");
      return true;
    } catch (err) {
      if (view === viewGeneration) setStatus(`恢复 MNI152 标准 MRI 失败：${err?.message || err}`);
      return false;
    }
  }

  function resetView() {
    if (!nv) return;
    nv.scene.pan2Dxyzmm = [0, 0, 0, 1];
    nv.setScale?.(1);
    nv.scene.crosshairPos = [0.5, 0.5, 0.5];
    nv.setCrosshairColor([0.23, 0.57, 0.98, 0.85]);
    nv.setRenderAzimuthElevation(125, 18);
    applyClipState();
    nv.drawScene();
    updateCoordText(null);
  }

  return {
    show,
    hide,
    resize,
    setLayout,
    toggleClip,
    toggleAtlas,
    openLocalFile,
    jumpToMni152,
    resetNative, jumpNative,
    registrationInput(file) {
      if (!templateGrid || isTemplateVolume) throw new Error("无法读取配准影像");
      return { template:templateGrid, native:registrationGrid(localVolume,/\.mg[zh]$/i.test(file.name)) };
    },
    restoreTemplate,
    resetView,
    isClipEnabled: () => clipEnabled,
    isAtlasEnabled: () => atlasEnabled,
  };
}
