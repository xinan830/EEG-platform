const GNM_TO_FSAVERAGE_RAS = [
  [-956.340790, -1.00364506, -3.25860302],
  [-3.29137584, 203.331709, 963.067366],
  [-0.309809036, 911.917857, -182.539978],
];
const GNM_TO_FSAVERAGE_OFFSET = [0.63322461, -106.88215721, -284.89180101];

export function gnmToFsaverageRas(rawVerts, vertexIndex) {
  if (!rawVerts || !Number.isInteger(vertexIndex) || vertexIndex < 0) return null;
  const offset = vertexIndex * 3;
  if (offset + 2 >= rawVerts.length) return null;
  const [x, y, z] = [rawVerts[offset], rawVerts[offset + 1], rawVerts[offset + 2]];
  if (![x, y, z].every(Number.isFinite)) return null;
  return GNM_TO_FSAVERAGE_RAS.map((row, index) =>
    x * row[0] + y * row[1] + z * row[2] + GNM_TO_FSAVERAGE_OFFSET[index]);
}

export function fsaverageMni305ToMni152(mni305Mm) {
  if (!mni305Mm || typeof mni305Mm.length !== "number" || mni305Mm.length < 3) return null;
  const x = Number(mni305Mm[0]);
  const y = Number(mni305Mm[1]);
  const z = Number(mni305Mm[2]);
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return null;
  return [
    0.9975 * x - 0.0073 * y + 0.0176 * z - 0.0429,
    0.0146 * x + 1.0009 * y - 0.0024 * z + 1.5496,
    -0.0130 * x - 0.0093 * y + 0.9971 * z + 1.1840,
  ];
}
