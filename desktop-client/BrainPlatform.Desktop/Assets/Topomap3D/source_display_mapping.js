export const SOURCE_MESH_ID = "fsaverage-ico5-pial-gnm";
export const DISPLAY_MESH_ID = "fsaverage-ico6-pial-gnm";
export const DISPLAY_MAPPING_ID = "fsaverage-ico5-to-ico6-pial-barycentric-v1";
export const DISPLAY_MESH_SHA256 = "0e5bcb1f6d234fcebbb4b35445801e878027a8569a602fc62e65d16da145d743";

export function validateIco5ToIco6Mapping(display, sourceCount, sourceHemiCount) {
  const displayCount = display?.vertex_count;
  const displayHemiCount = display?.lh_vertex_count;
  const indices = display?.sourceIndices;
  const weights = display?.barycentricWeights;
  const sourceToDisplay = display?.sourceToDisplay;
  if (display?.model_id !== DISPLAY_MESH_ID || display?.source_model_id !== SOURCE_MESH_ID ||
      display?.display_mapping_id !== DISPLAY_MAPPING_ID || display?.target_coordinate_frame !== "gnm_native" ||
      display?.model_version !== "v2" || display?.npz_sha256 !== DISPLAY_MESH_SHA256 ||
      !Number.isInteger(displayCount) || !Number.isInteger(displayHemiCount) ||
      indices?.length !== displayCount * 3 || weights?.length !== displayCount * 3 ||
      sourceToDisplay?.length !== sourceCount || displayHemiCount * 2 !== displayCount ||
      sourceHemiCount * 2 !== sourceCount) return null;
  for (let vertex = 0; vertex < displayCount; vertex++) {
    let sum = 0;
    const displayRight = vertex >= displayHemiCount;
    for (let corner = 0; corner < 3; corner++) {
      const offset = vertex * 3 + corner;
      const source = indices[offset], weight = weights[offset];
      if (!Number.isInteger(source) || source < 0 || source >= sourceCount ||
          !Number.isFinite(weight) || weight < -1e-5 || weight > 1.00001 ||
          (weight > 1e-5 && (source >= sourceHemiCount) !== displayRight)) return null;
      sum += weight;
    }
    if (Math.abs(sum - 1) > 1e-5) return null;
  }
  for (let vertex = 0; vertex < sourceCount; vertex++) {
    const expectedDisplay = vertex < sourceHemiCount ? vertex : displayHemiCount + vertex - sourceHemiCount;
    if (sourceToDisplay[vertex] !== expectedDisplay || indices[expectedDisplay * 3] !== vertex ||
        weights[expectedDisplay * 3] !== 1 || weights[expectedDisplay * 3 + 1] !== 0 ||
        weights[expectedDisplay * 3 + 2] !== 0) return null;
  }
  return { displayCount, displayHemiCount, sourceHemiCount, indices, weights, sourceToDisplay };
}

export function interpolateIco5ValuesToIco6(sourceValues, mapping) {
  if (!mapping || sourceValues.length !== mapping.sourceHemiCount * 2) return null;
  const result = new Float32Array(mapping.displayCount);
  for (let vertex = 0; vertex < result.length; vertex++) {
    const offset = vertex * 3;
    result[vertex] = sourceValues[mapping.indices[offset]] * mapping.weights[offset] +
      sourceValues[mapping.indices[offset + 1]] * mapping.weights[offset + 1] +
      sourceValues[mapping.indices[offset + 2]] * mapping.weights[offset + 2];
  }
  return result;
}

export function getDisplayIndexForSourceVertex(sourceVertex, mapping) {
  if (!mapping || !Number.isInteger(sourceVertex) || sourceVertex < 0 || sourceVertex >= mapping.sourceToDisplay.length) return -1;
  return mapping.sourceToDisplay[sourceVertex];
}
