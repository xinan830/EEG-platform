import test from "node:test";
import assert from "node:assert/strict";
import {
  validateIco5ToIco6Mapping,
  interpolateIco5ValuesToIco6,
  getDisplayIndexForSourceVertex,
  SOURCE_MESH_ID,
  DISPLAY_MESH_ID,
  DISPLAY_MAPPING_ID,
  DISPLAY_MESH_SHA256,
} from "../BrainPlatform.Desktop/Assets/Topomap3D/source_display_mapping.js";
import { evalDivergingColor } from "../BrainPlatform.Desktop/Assets/Topomap3D/source_color_scale.js";

function fixture() {
  return {
    model_id: DISPLAY_MESH_ID,
    source_model_id: SOURCE_MESH_ID,
    display_mapping_id: DISPLAY_MAPPING_ID,
    model_version: "v2",
    npz_sha256: DISPLAY_MESH_SHA256,
    target_coordinate_frame: "gnm_native",
    vertex_count: 6,
    lh_vertex_count: 3,
    sourceIndices: new Int32Array([0, 0, 0, 1, 1, 1, 0, 1, 0, 2, 2, 2, 3, 3, 3, 2, 3, 2]),
    barycentricWeights: new Float32Array([1, 0, 0, 1, 0, 0, 0.25, 0.75, 0, 1, 0, 0, 1, 0, 0, 0.6, 0.4, 0]),
    sourceToDisplay: new Int32Array([0, 1, 3, 4]),
  };
}

test("ico-5 values map barycentrically and preserve nested solver vertices", () => {
  const mapping = validateIco5ToIco6Mapping(fixture(), 4, 2);
  assert.ok(mapping);
  const mapped = interpolateIco5ValuesToIco6(new Float32Array([2, 6, 10, 14]), mapping);
  assert.deepEqual(Array.from(mapped.slice(0, 5)), [2, 6, 5, 10, 14]);
  assert.ok(Math.abs(mapped[5] - 11.6) < 1e-6);
  assert.equal(getDisplayIndexForSourceVertex(2, mapping), 3);
  assert.equal(getDisplayIndexForSourceVertex(4, mapping), -1);
});

test("mapping rejects cross-hemisphere weights and lost ico-5 identity", () => {
  const crossed = fixture();
  crossed.sourceIndices[6] = 2;
  assert.equal(validateIco5ToIco6Mapping(crossed, 4, 2), null);
  const identityLost = fixture();
  identityLost.sourceToDisplay[3] = 5;
  assert.equal(validateIco5ToIco6Mapping(identityLost, 4, 2), null);
});

test("full 81,924-vertex map validates and interpolates within the render budget", () => {
  const sourceCount = 20484, sourceHemiCount = 10242, displayCount = 81924, displayHemiCount = 40962;
  const sourceIndices = new Int32Array(displayCount * 3);
  const barycentricWeights = new Float32Array(displayCount * 3);
  const sourceToDisplay = new Int32Array(sourceCount);
  for (let vertex = 0; vertex < displayCount; vertex++) {
    const source = vertex < displayHemiCount
      ? vertex % sourceHemiCount
      : sourceHemiCount + (vertex - displayHemiCount) % sourceHemiCount;
    sourceIndices.fill(source, vertex * 3, vertex * 3 + 3);
    barycentricWeights[vertex * 3] = 1;
  }
  for (let source = 0; source < sourceCount; source++)
    sourceToDisplay[source] = source < sourceHemiCount ? source : displayHemiCount + source - sourceHemiCount;
  const t0 = performance.now();
  const mapping = validateIco5ToIco6Mapping({
    model_id: DISPLAY_MESH_ID, source_model_id: SOURCE_MESH_ID, display_mapping_id: DISPLAY_MAPPING_ID,
    model_version: "v2", npz_sha256: DISPLAY_MESH_SHA256,
    target_coordinate_frame: "gnm_native", vertex_count: displayCount, lh_vertex_count: displayHemiCount,
    sourceIndices, barycentricWeights, sourceToDisplay,
  }, sourceCount, sourceHemiCount);
  const scores = new Float32Array(sourceCount).map((_, index) => index / sourceCount);
  const displayScores = interpolateIco5ValuesToIco6(scores, mapping);
  assert.ok(mapping && displayScores?.length === displayCount);
  assert.ok(performance.now() - t0 < 5000, "display mapping validation and interpolation exceeded 5 s");
  assert.equal(displayScores[displayHemiCount + sourceHemiCount - 1], scores[sourceCount - 1]);
});

test("diverging color scale is neutral at zero and symmetric for positive/negative magnitudes", () => {
  const zero = evalDivergingColor(0, 1.0);
  assert.ok(Math.abs(zero[0] - zero[1]) < 1e-6 && Math.abs(zero[1] - zero[2]) < 1e-6);
  const pos = evalDivergingColor(0.8, 1.0);
  const neg = evalDivergingColor(-0.8, 1.0);
  assert.ok(pos[0] > pos[2] && neg[2] > neg[0]);
});
