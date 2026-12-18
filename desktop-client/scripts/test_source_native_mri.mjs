import test from "node:test";

test("automatic registration projects the latest point and clears failed mappings", async () => {
  const target = {snapshot:"input",mni152Mm:[2,3,4],label:"RMS"};
  const seen = [], caption = {}, mode = {classList:{toggle(){}}, addEventListener(){}};
  let deliver;
  const quality = {dataset:{}};
  const panel = {registrationInput:()=>({}),resetNative(){seen.length=0;},jumpNative(mm){seen.push(mm);return true;}};
  const native = createNativeMri({mode,quality,caption,panel:()=>panel,current:()=>target,
    host:{postMessage:m=>deliver(m)}});
  const open = () => new Promise(resolve=>{
    deliver=resolve;
    native.replace(new File(["scan"],"scan.nii"));
  });
  const msg = await open();
  assert.equal(msg.type,"registerMri");
  const result = {version:"t1-ras-ncc-v1",digest:msg.digest,score:.8,coverage:1,
    affine:[[1,0,0,10],[0,1,0,0],[0,0,1,-3],[0,0,0,1]]};
  native.receive({...msg,result});
  assert.match(quality.textContent,/模板映射 · 相关 0.800 · 范围覆盖 100.0%/);
  target.mni152Mm=[-4,8,9];
  native.sync();
  assert.deepEqual(seen,[[12,3,1],[6,8,6]]);
  const retry = await open();
  native.receive({...retry,result:{...result,score:.2}});
  assert.equal(quality.textContent,"未定位 · 仅浏览");
  native.sync();
  assert.equal(mode.value,"browse");
  assert.deepEqual(seen,[]);
});
import assert from "node:assert/strict";
import { readRegistration, createNativeMri } from "../BrainPlatform.Desktop/Assets/Topomap3D/source_native_mri.js";
import { mghAffine } from "../BrainPlatform.Desktop/Assets/Topomap3D/source_mgh_geometry.js";
import { NVImage } from "../BrainPlatform.Desktop/Assets/Topomap3D/vendor/niivue.min.js";

test("oblique MGH translation maps the half dimensions to the recorded scanner center", async () => {
  const bytes = new ArrayBuffer(284 + 16*20*24);
  const view = new DataView(bytes);
  [1,16,20,24,1,0].forEach((n,i) => view.setInt32(4*i,n));
  view.setInt16(28,1);
  [1,2,3, 0,1,0, -1,0,0, 0,0,1, 5,10,15].forEach((n,i) => view.setFloat32(30+4*i,n));
  const image = await NVImage.new(bytes, "test.mgh");
  image.hdr.affine = mghAffine(bytes);
  image.calculateRAS();
  assert.deepEqual(image.hdr.affine, [[0,-2,0,25],[1,0,0,2],[0,0,3,-21],[0,0,0,1]]);
  const pos = image.convertMM2Frac([5,10,15], true);
  assert.ok(Array.from(pos).every(n => Math.abs(n - 0.5) < 0.04));
});

test("only reviewed, correctly directed, matching transforms can project a template point", () => {
  const digest = "a".repeat(64);
  const link = { format: "mri-landmark-affine-v1", direction: "MNI152_to_scanner_RAS_mm",
    reviewed: true, template_sha256: "dbbd4542823c1e2b12265c9b7e3cf959ee02ff7829bbf05cdcfbecc0013a00fa",
    mri_sha256: digest, landmarks_sha256: digest, max_error_mm: 3,
    affine: [[1,0,0,7],[0,1,0,10],[0,0,1,-8],[0,0,0,1]] };
  assert.deepEqual(readRegistration(link,digest)([-8,0,3]), [-1,10,-5]);
  for (const patch of [{ reviewed:false }, { direction:"inverse" }, { max_error_mm:6 }, {mri_sha256:"b".repeat(64)}])
    assert.throws(() => readRegistration({...link,...patch}, digest));
  link.affine[0][0] = -1;
  assert.throws(() => readRegistration(link,digest));
  link.affine[0][0] = 0.01;
  assert.throws(() => readRegistration(link,digest));
});

test("individual results follow frame selection, not template coordinates, and expire across scans", async () => {
  const sent = [], seen = [];
  const target = {snapshot:"a", index:-2};
  const mode = {classList:{toggle(){}}, addEventListener(k,f){this.change=f;}};
  const panel = {resetNative(){}, jumpNative(mm){seen.push(mm);}};
  const native = createNativeMri({mode, current:()=>target, panel:()=>panel, caption:{}, host:{postMessage:m=>sent.push(m)}});
  const file = new File(["test"],"T1.mgz");
  native.replace(file);
  mode.value = "individual";
  mode.change();
  await new Promise(resolve=>setTimeout(resolve,30));
  const {id,digest} = sent[0];
  const peak = {position_mm:[5,6,7],value:3,hemi:"lh"};
  const msg = {id,snapshot:"a",result:{mri_sha256:digest,rms:peak,frames:[{...peak,time_s:2,position_mm:[1,2,3]}]}};
  native.receive(msg);
  target.index = 0;
  native.sync();
  native.replace(file);
  native.receive(msg);
  native.sync();
  assert.deepEqual(seen,[[5,6,7],[1,2,3]]);
});

test("changing recording while hashing the MRI cannot submit a request for the new recording", async () => {
  const sent = [], target = {snapshot:"old", index:-2};
  let release;
  const mode = {classList:{toggle(){}}, addEventListener(k,f){this.change=f;}};
  const native = createNativeMri({mode, current:()=>target, panel:()=>({resetNative(){}}),
    caption:{}, host:{postMessage:m=>sent.push(m)}});
  native.replace({name:"T1.mgz", arrayBuffer:()=>new Promise(resolve=>{release=resolve;})});
  mode.value = "individual";
  mode.change();
  target.snapshot = "new";
  native.sync();
  release(new ArrayBuffer(5));
  await crypto.subtle.digest("SHA-256", new ArrayBuffer(1));
  assert.equal(mode.value,"browse");
  assert.deepEqual(sent,[]);
});
