import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import { gnmToFsaverageRas, fsaverageMni305ToMni152, isValidSourcePeak, createSourceMriBridge } from "../BrainPlatform.Desktop/Assets/Topomap3D/source_mri_bridge.js";
import { isFractionInsideVolume, createMriPanel } from "../BrainPlatform.Desktop/Assets/Topomap3D/source_localization_mri_panel.js";
import { nearestTriangleVertexIndex } from "../BrainPlatform.Desktop/Assets/Topomap3D/scalp_cortex_meshes.js";
import * as THREE from "../BrainPlatform.Desktop/Assets/Topomap3D/vendor/three.module.min.js";
import { NVImage } from "../BrainPlatform.Desktop/Assets/Topomap3D/vendor/niivue.min.js";

function classList() {
  const values = new Set(["hidden"]);
  return {
    add: (value) => values.add(value),
    remove: (value) => values.delete(value),
    contains: (value) => values.has(value),
    toggle: (value, force) => force ? values.add(value) : values.delete(value),
  };
}

function button() {
  return { classList: classList(), textContent: "", addEventListener(type, fn) { this[`on${type}`] = fn; } };
}

function bridgeFixture() {
  const listeners = {};
  const panel = {
    jumps: [],
    async jumpToMni152(point, label) { this.jumps.push({ point, label }); return true; },
    async openLocalFile() { return true; },
    async restoreTemplate() { return true; },
    hide() {}, resize() {}, captureCanvasDataUrl() { return "data:image/png;base64,test"; },
    setLayout() {}, toggleClip() { return true; }, async toggleAtlas() { return false; }, resetView() {},
  };
  const hostEl = { classList: classList() };
  const topBarEl = { classList: classList() };
  const fileInputEl = {
    value: "", files: [{ name: "subject.nii.gz" }],
    addEventListener(type, fn) { listeners[type] = fn; },
  };
  const templateButton = button();
  const coordEl = { textContent: "" };
  const bridge = createSourceMriBridge({
    hostEl, canvasEl: {}, statusEl: {}, coordEl, topBarEl,
    layoutSelectEl: null, backBtnEl: button(), clipBtnEl: button(), atlasBtnEl: button(),
    openBtnEl: button(), fileInputEl, resetBtnEl: button(), restoreBtnEl: templateButton, createPanel: () => panel,
  });
  return { bridge, panel, fileInputEl, listeners, templateButton, hostEl, topBarEl, coordEl };
}

function mriPanelFixture() {
  globalThis.window = { devicePixelRatio: 1 };
  const nvState = { volumes: [], opacityChanges: [], failTemplate: false, initializationDelay: null, mm2fracCalls: 0 };
  const nvOptions = [];
  class FakeNiiVue {
    constructor(options) { nvOptions.push(options); this.volumes = nvState.volumes; this.scene = nvState.scene = { crosshairPos: [0.5, 0.5, 0.5] }; }
    async attachToCanvas() { nvState.onAttach?.(); await nvState.initializationDelay; }
    async loadVolumes(items) { this.volumes.splice(0, this.volumes.length, { name: items[0].url, opacity: 1 }); }
    async addVolumeFromUrl(item) {
      if (nvState.failTemplate && item.url.includes("mni152_t1_1mm")) throw new Error("template unavailable");
      nvState.onAdd?.();
      await nvState.addDelay;
      const volume = { name: item.url, opacity: item.opacity ?? 1 };
      this.volumes.push(volume);
      return volume;
    }
    async loadFromFile(file) {
      if (file.fail) throw new Error("invalid image");
      file.onStart?.();
      await file.delay;
      this.volumes.push({ name: file.name, opacity: 1 });
    }
    removeVolume(volume) { const index = this.volumes.indexOf(volume); if (index >= 0) this.volumes.splice(index, 1); }
    setOpacity(index, opacity) { this.volumes[index].opacity = opacity; nvState.opacityChanges.push([this.volumes[index].name, opacity]); }
    setSliceType() {}
    setMultiplanarLayout() {}
    setSliceMM() {}
    setVolumeRenderIllumination() {}
    setClipPlane() {}
    setRenderAzimuthElevation() {}
    updateGLVolume() {}
    resizeListener() {}
    drawScene() {}
    mm2frac() { nvState.mm2fracCalls++; return [0.5, 0.5, 0.5]; }
    setCrosshairColor() {}
  }
  const classState = classList();
  const container = { classList: classState };
  const canvas = { width: 0, height: 0, getBoundingClientRect: () => ({ width: 400, height: 300 }) };
  const statusEl = { textContent: "", classList: classList() };
  const coordEl = { textContent: "" };
  const panel = createMriPanel({
    container, canvas, statusEl, coordEl,
    loadNiiVue: async () => ({
      Niivue: FakeNiiVue,
      SLICE_TYPE: { MULTIPLANAR: 1, RENDER: 2, AXIAL: 3, CORONAL: 4, SAGITTAL: 5 },
      SHOW_RENDER: { ALWAYS: 1 }, MULTIPLANAR_TYPE: { GRID: 1 },
    }),
  });
  return { panel, nvState, statusEl, nvOptions, container, coordEl };
}

test("fsaverageMni305ToMni152 matches FreeSurfer affine and rejects invalid inputs", () => {
  const actual = fsaverageMni305ToMni152([-59.15993452, -58.21661279, 2.28073541]);
  const expected = [-58.58981247, -57.58861655, 4.76861493];
  assert.ok(actual && actual.every((v, i) => Math.abs(v - expected[i]) < 1e-4));
  assert.equal(fsaverageMni305ToMni152(null), null);
  assert.equal(fsaverageMni305ToMni152([1, Number.NaN, 3]), null);
});

test("packaged MNI152 0.74mm T1 contains affine-mapped fsaverage cortical coordinates inside brain tissue", async () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const mriDir = resolve(here, "../BrainPlatform.Desktop/Assets/Topomap3D/mri");
  const raw = gunzipSync(readFileSync(resolve(mriDir, "mni152_t1_1mm.nii.gz")));
  const buffer = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
  const t1 = await NVImage.new(buffer, "mni152_t1_1mm.nii.gz");
  const dims = t1.hdr.dims.slice(1, 4);
  assert.deepEqual(dims, [207, 256, 215]);
  const sourcePoints = [
    [-38.83454895, -19.01935577, 66.90840912],
    [28.35780334, -12.41964149, 60.66483307],
    [-59.15993452, -58.21661279, 2.28073541],
    [46.86644745, -22.51388931, -30.42897606],
  ];
  for (const mni305 of sourcePoints) {
    const mni152 = fsaverageMni305ToMni152(mni305);
    const frac = Array.from(t1.convertMM2Frac(mni152, true));
    assert.ok(isFractionInsideVolume(frac), `${mni152.join(", ")} mapped outside: ${frac.join(", ")}`);
    const i = Math.round(frac[0] * (dims[0] - 1));
    const j = Math.round(frac[1] * (dims[1] - 1));
    const k = Math.round(frac[2] * (dims[2] - 1));
    const intensity = t1.img[i + j * dims[0] + k * dims[0] * dims[1]];
    assert.ok(intensity > 10, `expected brain tissue (>10) at [${i},${j},${k}], got ${intensity}`);
  }
});

test("display vertex inverse maps independent fsaverage pial fixtures into MRI RAS mm", () => {
  const cases = [
    [[0.0408302657, 0.3876995146, 0.0095170755], [-38.83454895, -19.01935577, 66.90840912]],
    [[-0.0294503514, 0.3823775649, 0.0172533095], [28.35780334, -12.41964149, 60.66483307]],
    [[-0.0487357154, 0.2845035493, 0.0273701176], [46.86644745, -22.51388931, -30.42897606]],
  ];
  for (const [gnm, expectedRas] of cases) {
    const actual = gnmToFsaverageRas(gnm, 0);
    assert.ok(actual.every((value, index) => Math.abs(value - expectedRas[index]) < 0.002));
  }
});

test("invalid surface vertex indices and non-finite coordinates are rejected", () => {
  assert.equal(gnmToFsaverageRas([1, 2, 3], -1), null);
  assert.equal(gnmToFsaverageRas([1, 2, 3], 1), null);
  assert.equal(gnmToFsaverageRas([1, Number.NaN, 3], 0), null);
});

test("MRI peak navigation requires a valid hemisphere, in-range vertex, and finite MRI RAS", () => {
  assert.equal(isValidSourcePeak({ peakHemi: "rh", peakVertexIndex: 10241, peakPositionMm: [1, 2, 3] }), true);
  assert.equal(isValidSourcePeak({ peakHemi: "rh", peakVertexIndex: 10242, peakPositionMm: [1, 2, 3] }), false);
  assert.equal(isValidSourcePeak({ peakHemi: "unknown", peakVertexIndex: 2, peakPositionMm: [1, 2, 3] }), false);
  assert.equal(isValidSourcePeak({ peakHemi: "lh", peakVertexIndex: 2, peakPositionMm: [1, Number.NaN, 3] }), false);
});

test("MRI volume bounds reject out-of-volume points instead of clamping", () => {
  assert.equal(isFractionInsideVolume(new Float32Array([0, 0.5, 1])), true);
  assert.equal(isFractionInsideVolume([0.5, 0.5, 0.5]), true);
  assert.equal(isFractionInsideVolume([-0.001, 0.5, 0.5]), false);
  assert.equal(isFractionInsideVolume([0.5, 1.001, 0.5]), false);
  assert.equal(isFractionInsideVolume([0.5, Number.NaN, 0.5]), false);
});

test("surface click selects the nearest triangle vertex to the ray hit", () => {
  const positions = new THREE.BufferAttribute(new Float32Array([
    0, 0, 0,
    10, 0, 0,
    0, 10, 0,
  ]), 3);
  assert.equal(nearestTriangleVertexIndex({ x: 1, y: 1, z: 0 }, positions, [0, 1, 2]), 0);
  assert.equal(nearestTriangleVertexIndex({ x: 8, y: 1, z: 0 }, positions, [0, 1, 2]), 1);
  assert.equal(nearestTriangleVertexIndex({ x: 1, y: 8, z: 0 }, positions, [0, 1, 2]), 2);
});

test("unregistered local MRI disables template jumps and shows restore button until restored", async () => {
  const { bridge, panel, fileInputEl, listeners, templateButton } = bridgeFixture();
  assert.equal(templateButton.disabled, true);
  assert.equal(templateButton.classList.contains("hidden"), true);
  await listeners.change({ target: fileInputEl });
  assert.equal(templateButton.disabled, false);
  assert.equal(templateButton.classList.contains("hidden"), false);
  assert.equal(await bridge.openAndLocate({ mni305Mm: [1, 2, 3], label: "test" }), false);
  assert.equal(panel.jumps.length, 0);
  await templateButton.onclick();
  assert.equal(templateButton.disabled, true);
  assert.equal(templateButton.classList.contains("hidden"), true);
  assert.equal(panel.jumps.length, 1);
  const expectedMni152 = fsaverageMni305ToMni152([1, 2, 3]);
  assert.ok(panel.jumps[0].point.every((v, i) => Math.abs(v - expectedMni152[i]) < 1e-9));
});

test("failed template restore keeps restore action visible and enabled for the local MRI", async () => {
  const { bridge: _bridge, panel, fileInputEl, listeners, templateButton } = bridgeFixture();
  await listeners.change({ target: fileInputEl });
  panel.restoreTemplate = async () => false;
  await templateButton.onclick();
  assert.equal(templateButton.disabled, false);
  assert.equal(templateButton.classList.contains("hidden"), false);
});

test("closing during source navigation prevents a late result from reopening MRI", async () => {
  const { bridge, panel, hostEl, topBarEl } = bridgeFixture();
  let finishJump;
  panel.jumpToMni152 = () => new Promise((resolve) => { finishJump = resolve; });
  const pending = bridge.openAndLocate({ mni305Mm: [1, 2, 3], label: "test" });
  bridge.close();
  finishJump(true);
  assert.equal(await pending, false);
  assert.equal(hostEl.classList.contains("hidden"), true);
  assert.equal(topBarEl.classList.contains("hidden"), true);
});

test("closing during template restoration prevents its completion from reopening MRI", async () => {
  const { bridge, panel, listeners, fileInputEl, templateButton, hostEl } = bridgeFixture();
  await bridge.openAndLocate({ mni305Mm: [1, 2, 3], label: "test" });
  await listeners.change({ target: fileInputEl });
  let finishRestore;
  panel.restoreTemplate = () => new Promise((resolve) => { finishRestore = resolve; });
  const pending = templateButton.onclick();
  bridge.close();
  finishRestore(true);
  await pending;
  assert.equal(hostEl.classList.contains("hidden"), true);
});

test("restoring a template locates only the latest frame after local viewing", async () => {
  const { bridge, panel, listeners, fileInputEl, templateButton } = bridgeFixture();
  await bridge.openAndLocate({ mni305Mm: [1, 2, 3], label: "initial" });
  await listeners.change({ target: fileInputEl });
  let finish;
  panel.restoreTemplate = () => new Promise((resolve) => { finish = resolve; });
  const restore = templateButton.onclick();
  await bridge.syncIfVisible({ mni305Mm: [-22, 4, 9], label: "latest" });
  assert.equal(panel.jumps.length, 1);
  finish(true);
  await restore;
  assert.deepEqual(panel.jumps[1], { point: fsaverageMni305ToMni152([-22, 4, 9]), label: "latest" });
});

test("returning during restore keeps the local volume across immediate re-entry", async () => {
  const { panel, nvState } = mriPanelFixture();
  await panel.show();
  await panel.openLocalFile({ name: "local.mgz" });
  let finish;
  const started = new Promise((resolve) => { nvState.onAdd = resolve; });
  nvState.addDelay = new Promise((resolve) => { finish = resolve; });
  const restore = panel.restoreTemplate();
  await started;
  panel.hide();
  await panel.show();
  finish();
  assert.equal(await restore, false);
  assert.deepEqual(nvState.volumes.map(v => v.name), ["local.mgz"]);
  assert.equal(await panel.jumpToMni152([2, 3, 4], "blocked"), false);
});

test("queued jump and local import cannot replace the template after return", async () => {
  const { panel, nvState, container } = mriPanelFixture();
  await panel.show();
  let finish, onStart;
  const started = new Promise((resolve) => { onStart = resolve; });
  const delay = new Promise((resolve) => { finish = resolve; });
  const upload = panel.openLocalFile({ name: "local.mgz", delay, onStart });
  await started;
  const pending = panel.jumpToMni152([1, 2, 3], "stale");
  panel.hide();
  finish();
  assert.equal(await upload, false);
  assert.equal(await pending, false);
  assert.equal(container.classList.contains("hidden"), true);
  assert.deepEqual(nvState.volumes.map(v => v.name), ["./mri/mni152_t1_1mm.nii.gz"]);
  assert.equal(await panel.jumpToMni152([3, 2, 1], "new"), true);
  assert.equal(nvState.mm2fracCalls, 1);
});

test("local MRI replacement, atlas opacity, and template restore keep volume indices coherent", async () => {
  const { panel, nvState, nvOptions } = mriPanelFixture();
  await panel.show();
  assert.equal(nvOptions[0]?.dragAndDropEnabled, false);
  assert.equal(nvState.volumes.length, 1);
  assert.equal(await panel.toggleAtlas(), true);
  assert.equal(nvState.volumes.length, 2);
  assert.equal(await panel.toggleAtlas(), false);
  assert.equal(nvState.volumes[1].opacity, 0);
  assert.equal(await panel.openLocalFile({ name: "subject.mgh" }), true);
  assert.deepEqual(nvState.volumes.map((volume) => volume.name), ["subject.mgh"]);
  assert.equal(await panel.jumpToMni152([1, 2, 3], "must be blocked"), false);
  assert.equal(await panel.restoreTemplate(), true);
  assert.deepEqual(nvState.volumes.map((volume) => volume.name), ["./mri/mni152_t1_1mm.nii.gz"]);
  assert.equal(await panel.jumpToMni152([1, 2, 3], "template"), true);
});

test("native MRI resets peripheral cursor and zoom; frame changes never label it with template peaks", async () => {
  const { panel, nvState } = mriPanelFixture();
  await panel.show();
  nvState.scene.crosshairPos = [0.2, 0.4, 0.98];
  nvState.scene.pan2Dxyzmm = [15, -5, 1, 3];
  panel.toggleClip();
  assert.equal(await panel.openLocalFile({ name: "local.nii" }), true);
  assert.deepEqual(nvState.scene.crosshairPos, [0.5, 0.5, 0.5]);
  assert.deepEqual(nvState.scene.pan2Dxyzmm, [0, 0, 0, 1]);
  assert.equal(panel.isClipEnabled(), false);
  const { bridge, listeners, fileInputEl, coordEl } = bridgeFixture();
  await bridge.openAndLocate({ mni305Mm: [5, 6, 7], label: "template peak A" });
  await listeners.change({ target: fileInputEl });
  await bridge.syncIfVisible({ mni305Mm: [1, 2, 3], label: "template peak B" });
  assert.doesNotMatch(coordEl.textContent, /template peak/);
  assert.match(coordEl.textContent, /未.*配准/);
  assert.equal(bridge.captureCanvasDataUrl(), null);
});

test("failed template restore leaves the current local MRI intact", async () => {
  const { panel, nvState, statusEl } = mriPanelFixture();
  await panel.show();
  assert.equal(await panel.openLocalFile({ name: "subject.nii.gz" }), true);
  nvState.failTemplate = true;
  assert.equal(await panel.restoreTemplate(), false);
  assert.deepEqual(nvState.volumes.map((volume) => volume.name), ["subject.nii.gz"]);
  assert.match(statusEl.textContent, /恢复 MNI152 标准 MRI 失败/);
});

test("failed local MRI import leaves the active template volume intact", async () => {
  const { panel, nvState, statusEl } = mriPanelFixture();
  await panel.show();
  assert.equal(await panel.openLocalFile({ name: "broken.nii", fail: true }), false);
  assert.deepEqual(nvState.volumes.map((volume) => volume.name), ["./mri/mni152_t1_1mm.nii.gz"]);
  assert.match(statusEl.textContent, /本地 MRI 加载失败/);
  assert.equal(await panel.jumpToMni152([1, 2, 3], "template"), true);
});

test("closing during MRI initialization cancels the pending source jump", async () => {
  const { panel, nvState, container } = mriPanelFixture();
  let finishAttach;
  const attachStarted = new Promise((resolve) => { nvState.onAttach = resolve; });
  nvState.initializationDelay = new Promise((resolve) => { finishAttach = resolve; });
  const pending = panel.jumpToMni152([1, 2, 3], "test");
  await attachStarted;
  panel.hide();
  finishAttach();
  assert.equal(await pending, false);
  assert.equal(container.classList.contains("hidden"), true);
  assert.equal(nvState.mm2fracCalls, 0);
});

test("coordinate display omits NiiVue's opaque voxel/value string", async () => {
  const { panel, nvOptions, coordEl } = mriPanelFixture();
  await panel.show();
  nvOptions[0].onLocationChange({ mm: [-10.1, -42.9, 2], string: "-10×-43×2×0 = 58.073" });
  assert.match(coordEl.textContent, /RAS \(-10\.1, -42\.9, 2\.0\) mm/);
  assert.doesNotMatch(coordEl.textContent, /58\.073/);
});

test("concurrent local imports serialize and unsupported files cannot add meshes", async () => {
  const { panel, nvState } = mriPanelFixture();
  await panel.show();
  assert.equal(await panel.openLocalFile({ name: "subject.obj" }), false);
  const first = panel.openLocalFile({ name: "first.nii", delay: new Promise((resolve) => setTimeout(resolve, 10)) });
  const second = panel.openLocalFile({ name: "second.nii" });
  assert.deepEqual(await Promise.all([first, second]), [true, true]);
  assert.deepEqual(nvState.volumes.map((volume) => volume.name), ["second.nii"]);
});
