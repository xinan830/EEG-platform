// Preserve file voxel order (x fastest) and the scanner-RAS mm affine.
export function registrationGrid(volume, mgh = false) {
  const h = volume.hdr, a = h.affine;
  const dims = h.dims.slice(1,4);
  if ((!mgh && ((h.xyzt_units & 7) !== 2 || !(h.sform_code > 0 || h.qform_code > 0))) ||
      h.dims[4] > 1 || volume.img.length !== dims[0]*dims[1]*dims[2] || h.scl_slope < 0)
    throw new Error("自动配准需要方向和毫米单位明确的单幅三维 T1");
  const step = [0,1,2].map(i => Math.max(1, Math.ceil(dims[i]/112),
    Math.round(2.2 / Math.hypot(a[0][i],a[1][i],a[2][i]))));
  const shape = step.map((s,i)=>Math.ceil(dims[i]/s));
  const affine = Array.from(a,row=>Array.from(row,(v,j)=>v*(step[j] ?? 1)));
  const samples = new Float32Array(shape[0]*shape[1]*shape[2]);
  let n = 0;
  for (let z=0; z<dims[2]; z+=step[2])
    for (let y=0; y<dims[1]; y+=step[1])
      for (let x=0; x<dims[0]; x+=step[0])
        samples[n++] = volume.img[x+dims[0]*(y+dims[1]*z)];
  const sorted = samples.slice().sort();
  const low = sorted[0], high = sorted[Math.floor(n*.998)];
  if (!(high>low) || !Number.isFinite(sorted[n-1])) throw new Error("T1 强度无效");
  const bytes = Uint8ClampedArray.from(samples,v=>255*(v-low)/(high-low));
  let data = "";
  for (let i=0;i<n;i+=16384) data += String.fromCharCode(...bytes.subarray(i,i+16384));
  return {shape, affine, data:btoa(data)};
}
