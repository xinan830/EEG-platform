// MGH stores the RAS direction of each voxel axis, followed by the volume center.
// The bundled reader uses a transposed product for the translation of oblique volumes.
export function mghAffine(header) {
  const view = new DataView(header);
  if (view.getInt32(0) !== 1 || view.getInt16(28) !== 1) throw new Error("MGH 缺少有效 RAS 几何");
  const axes = [0, 1, 2];
  const affine = axes.map(i => {
    const row = axes.map(j => view.getFloat32(42 + 12*j + 4*i) * view.getFloat32(30 + 4*j));
    const half = row.reduce((sum,x,j) => sum + x * view.getInt32(4 + j*4) / 2, 0);
    return [...row, view.getFloat32(78 + i*4) - half];
  });
  const [[a,b,c],[d,e,f],[g,h,i]] = affine;
  if (!affine.flat().every(Number.isFinite) || Math.abs(a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g)) < 1e-8)
    throw new Error("MGH 坐标变换不可逆");
  return [...affine, [0,0,0,1]];
}

export async function localMghGeometry(file) {
  if (!/\.mg[zh]$/i.test(file.name) || !file.stream) return null;
  const stream = /\.mgz$/i.test(file.name)
    ? file.stream().pipeThrough(new DecompressionStream("gzip")) : file.stream();
  const reader = stream.getReader();
  const header = new Uint8Array(90);
  try {
    for (let cursor = 0; cursor < header.length;) {
      const { value, done } = await reader.read();
      if (done) throw new Error("MGH 文件头不完整");
      header.set(value.subarray(0, header.length - cursor), cursor);
      cursor += value.length;
    }
    return mghAffine(header.buffer);
  } finally {
    await reader.cancel();
  }
}

export async function loadLocalVolume(nv, file) {
  const affine = await localMghGeometry(file);
  const count = nv.volumes.length;
  try {
    await nv.loadFromFile(file);
    const volume = nv.volumes.length === count + 1 ? nv.volumes[count] : null;
    if (!volume) throw new Error("未生成唯一的 MRI 体积");
    if (affine) {
      volume.hdr.affine = affine;
      volume.calculateRAS();
    }
    return volume;
  } catch (err) {
    for (const extra of nv.volumes.slice(count)) nv.removeVolume(extra);
    throw err;
  }
}
