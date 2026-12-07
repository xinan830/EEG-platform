import * as THREE from "./vendor/three.module.min.js";
import { srgbToLinear } from "./colormaps.js";
import { decodeB64, ensureOutwardNormals } from "./scalp_cortex_meshes.js";

export function hexToRgb01(hex) {
  const h = (hex || "#94A3B8").replace("#", "");
  return [parseInt(h.slice(0, 2), 16) / 255, parseInt(h.slice(2, 4), 16) / 255, parseInt(h.slice(4, 6), 16) / 255];
}

function normalizeVec(dx, dy, dz, fallback = [0, 1, 0]) {
  const len = Math.hypot(dx, dy, dz);
  return len > 1e-6 ? [dx / len, dy / len, dz / len] : fallback;
}

export function computeCortexExplodeData(normVerts, cortexData) {
  const vCount = cortexData.vCount;
  const dirs = new Float32Array(vCount * 3);
  let cx = 0, cy = 0, cz = 0;
  for (let i = 0; i < vCount; i++) {
    cx += normVerts[i * 3]; cy += normVerts[i * 3 + 1]; cz += normVerts[i * 3 + 2];
  }
  cx /= Math.max(1, vCount); cy /= Math.max(1, vCount); cz /= Math.max(1, vCount);

  const computeCentroids = (ids) => {
    if (!ids) return null;
    const sums = new Map(), cnts = new Map();
    for (let i = 0; i < vCount; i++) {
      const id = ids[i];
      if (!id) continue;
      let s = sums.get(id);
      if (!s) { s = [0, 0, 0]; sums.set(id, s); cnts.set(id, 0); }
      s[0] += normVerts[i * 3]; s[1] += normVerts[i * 3 + 1]; s[2] += normVerts[i * 3 + 2];
      cnts.set(id, cnts.get(id) + 1);
    }
    const ctrs = new Map();
    for (const [id, s] of sums.entries()) {
      const c = cnts.get(id);
      ctrs.set(id, [s[0] / c, s[1] / c, s[2] / c]);
    }
    return ctrs;
  };

  const lobeIds = cortexData.atlases?.lobes?.regionIds;
  const allenIds = cortexData.atlases?.allen?.regionIds;
  const lobeCtrs = computeCentroids(lobeIds);
  const allenCtrs = computeCentroids(allenIds);
  const regionDirs = new Map();
  if (allenCtrs) {
    for (const [id, rc] of allenCtrs.entries()) {
      regionDirs.set(id, normalizeVec(rc[0] - cx, rc[1] - cy, rc[2] - cz, [0, 1, 0]));
    }
  }

  for (let i = 0; i < vCount; i++) {
    const lx = normVerts[i * 3] - cx, ly = normVerts[i * 3 + 1] - cy, lz = normVerts[i * 3 + 2] - cz;
    const lc = lobeCtrs?.get(lobeIds?.[i]);
    const gc = allenCtrs?.get(allenIds?.[i]);
    let dx = lx, dy = ly, dz = lz;
    if (lc) {
      const [ldx, ldy, ldz] = normalizeVec(lc[0] - cx, lc[1] - cy, lc[2] - cz);
      dx = ldx * 0.72; dy = ldy * 0.72; dz = ldz * 0.72;
      if (gc) {
        const [gdx, gdy, gdz] = normalizeVec(gc[0] - lc[0], gc[1] - lc[1], gc[2] - lc[2]);
        dx += gdx * 0.28; dy += gdy * 0.28; dz += gdz * 0.28;
      }
    }
    const [nx, ny, nz] = normalizeVec(dx, dy, dz);
    dirs[i * 3] = nx; dirs[i * 3 + 1] = ny; dirs[i * 3 + 2] = nz;
  }
  return { dirs, regionDirs };
}

export function computeSubgroupExplodeVectors(entry) {
  const sums = new Map(), cnts = new Map();
  const pos = entry.basePositions;
  for (let v = 0; v < entry.regionIds.length; v++) {
    const rid = entry.regionIds[v];
    if (!rid) continue;
    let s = sums.get(rid);
    if (!s) { s = [0, 0, 0]; sums.set(rid, s); cnts.set(rid, 0); }
    s[0] += pos[v * 3]; s[1] += pos[v * 3 + 1]; s[2] += pos[v * 3 + 2];
    cnts.set(rid, cnts.get(rid) + 1);
  }

  const byGroup = new Map();
  for (const [rid, s] of sums.entries()) {
    const c = cnts.get(rid);
    const info = entry.regionsById.get(rid);
    const gid = info?.group || entry.gid;
    if (!byGroup.has(gid)) byGroup.set(gid, []);
    byGroup.get(gid).push({ rid, info, center: [s[0] / c, s[1] / c, s[2] / c] });
  }

  const regionExplodeVecs = new Map();
  const regionUnitDirs = new Map();
  for (const items of byGroup.values()) {
    let gx = 0, gy = 0, gz = 0;
    for (const it of items) { gx += it.center[0]; gy += it.center[1]; gz += it.center[2]; }
    gx /= Math.max(1, items.length); gy /= Math.max(1, items.length); gz /= Math.max(1, items.length);

    let maxD = 0.06;
    for (const it of items) {
      const d = Math.hypot(it.center[0] - gx, it.center[1] - gy, it.center[2] - gz);
      if (d > maxD) maxD = d;
    }
    const baseSpan = Math.max(0.11, Math.min(0.28, maxD * 1.15));

    for (const it of items) {
      const dx = it.center[0] - gx, dy = it.center[1] - gy, dz = it.center[2] - gz;
      const dist = Math.hypot(dx, dy, dz);
      const fb = normalizeVec(it.info?.hemi === "lh" ? 1 : (it.info?.hemi === "rh" ? -1 : 0), 0.7, 0.4);
      const dir = dist > 1e-4 ? [dx / dist, dy / dist, dz / dist] : fb;
      const mag = (0.45 + 0.55 * (dist / maxD)) * baseSpan;
      regionUnitDirs.set(it.rid, dir);
      regionExplodeVecs.set(it.rid, [dir[0] * mag, dir[1] * mag, dir[2] * mag]);
    }
  }
  entry.regionExplodeVecs = regionExplodeVecs;
  entry.regionUnitDirs = regionUnitDirs;
}

export function buildDeepEntries(deepPayload, mapPoint, layers, deepGroup) {
  if (!deepPayload?.groups) return { deepEntries: [], regions: [] };
  const regionsById = new Map((deepPayload.regions || []).map((r) => [r.id, r]));
  const deepEntries = [];

  for (const [gid, grp] of Object.entries(deepPayload.groups)) {
    const rawVerts = decodeB64(grp.vertices_f32_b64, Float32Array);
    const rawTris = decodeB64(grp.triangles_i32_b64, Int32Array);
    const sulc = decodeB64(grp.sulc_f32_b64, Float32Array);
    const regionIds = decodeB64(grp.region_ids_i16_b64, Int16Array);
    const vCount = rawVerts.length / 3;
    const normVerts = new Float32Array(rawVerts.length);
    for (let i = 0; i < vCount; i++) {
      const [x, y, z] = mapPoint(rawVerts[i * 3], rawVerts[i * 3 + 1], rawVerts[i * 3 + 2]);
      normVerts[i * 3] = x; normVerts[i * 3 + 1] = y; normVerts[i * 3 + 2] = z;
    }
    const indices = new Uint32Array(rawTris);
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(normVerts, 3));
    geom.setIndex(new THREE.BufferAttribute(indices, 1));
    ensureOutwardNormals(geom, indices, 16);

    const colors = new Float32Array(vCount * 3);
    for (let i = 0; i < vCount; i++) {
      const [r, g, b] = hexToRgb01(regionsById.get(regionIds[i])?.color);
      const ao = 1.0 - 0.26 * Math.max(0, Math.min(1, (sulc[i] + 0.15) * 0.55));
      colors[i * 3] = srgbToLinear(r * ao);
      colors[i * 3 + 1] = srgbToLinear(g * ao);
      colors[i * 3 + 2] = srgbToLinear(b * ao);
    }
    geom.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    const mat = new THREE.MeshStandardMaterial({
      vertexColors: true, roughness: gid === "ventricles_cc" ? 0.28 : 0.40, metalness: 0.04,
    });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.renderOrder = 2;
    mesh.visible = !!layers[gid];
    deepGroup.add(mesh);
    const entry = {
      gid, mesh, regionIds, regionsById,
      regionKeys: new Map((deepPayload.regions || []).filter((r) => r.group === gid).map((r) => [r.id, r.code])),
      baseColors: new Float32Array(colors), basePositions: new Float32Array(normVerts), baseIndices: new Uint32Array(indices),
      filterKey: "", lhTri: grp.lh_triangle_count || 0, midTri: grp.mid_triangle_count || 0,
      rhTri: grp.rh_triangle_count || 0, totalTri: rawTris.length / 3,
    };
    computeSubgroupExplodeVectors(entry);
    deepEntries.push(entry);
  }
  return { deepEntries, regions: deepPayload.regions || [] };
}

export function buildHindbrainEntry(hbMesh, hindbrainPayload) {
  const regionIds = hbMesh.geometry.userData.regionIds;
  const regions = hindbrainPayload.regions || [];
  const regionsById = new Map(regions.map((r) => [r.id, r]));
  const baseColors = new Float32Array(hbMesh.geometry.getAttribute("color").array);
  const soloColors = new Float32Array(baseColors.length);
  for (let i = 0; i < regionIds.length; i++) {
    const rid = regionIds[i];
    const [r, g, b] = hexToRgb01(regionsById.get(rid)?.color);
    const lum = Math.min(1.05, Math.max(0.45, Math.sqrt(Math.max(0.05, baseColors[i * 3] / 0.72))));
    soloColors[i * 3] = srgbToLinear(r * lum);
    soloColors[i * 3 + 1] = srgbToLinear(g * lum);
    soloColors[i * 3 + 2] = srgbToLinear(b * lum);
  }
  const entry = {
    gid: "hindbrain", mesh: hbMesh, regionIds, regionsById,
    regionKeys: new Map(regions.map((r) => [r.id, r.code])),
    regionGroups: new Map(regions.map((r) => [r.id, r.group])),
    baseIndices: new Uint32Array(hbMesh.geometry.userData.baseIndices),
    basePositions: new Float32Array(hbMesh.geometry.getAttribute("position").array),
    baseColors, soloColors, filterKey: "",
    lhTri: hindbrainPayload.lh_triangle_count || 0, midTri: 0,
    rhTri: (hindbrainPayload.triangle_count || 0) - (hindbrainPayload.lh_triangle_count || 0),
    totalTri: hindbrainPayload.triangle_count || 0,
  };
  computeSubgroupExplodeVectors(entry);
  return entry;
}

export function filterStructureEntryTriangles(entry, st) {
  const filterKey = `${st.soloSystem || ""}|${st.hemi}|${st.isolatedRegionId || ""}|${[...st.hiddenRegionIds].sort().join(",")}|${Object.values(st.layers).join(",")}`;
  if (filterKey === entry.filterKey) return;
  entry.filterKey = filterKey;
  if (st.soloSystem === "whole") {
    const indices = [];
    for (let i = 0; i < entry.baseIndices.length; i += 3) {
      const tri = i / 3;
      const rid = entry.regionIds[entry.baseIndices[i]];
      const key = entry.regionKeys.get(rid);
      const grp = entry.regionGroups?.get(rid) || entry.gid;
      const inHemi = st.hemi === "both" || (st.hemi === "lh" && tri < entry.lhTri + entry.midTri) || (st.hemi === "rh" && tri >= entry.lhTri);
      const vis = !!st.layers[grp] && inHemi && (st.isolatedRegionId !== null ? key === st.isolatedRegionId : !st.hiddenRegionIds.has(key));
      if (vis) indices.push(entry.baseIndices[i], entry.baseIndices[i + 1], entry.baseIndices[i + 2]);
    }
    entry.mesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(indices), 1));
    entry.mesh.visible = indices.length > 0;
    return;
  }
  if (st.soloSystem) {
    const indices = [];
    for (let i = 0; i < entry.baseIndices.length; i += 3) {
      const grp = entry.regionGroups?.get(entry.regionIds[entry.baseIndices[i]]) || entry.gid;
      if (grp === st.soloSystem) indices.push(entry.baseIndices[i], entry.baseIndices[i + 1], entry.baseIndices[i + 2]);
    }
    entry.mesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(indices), 1));
    entry.mesh.visible = indices.length > 0;
    return;
  }
  entry.mesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(entry.baseIndices), 1));
  entry.mesh.visible = entry.gid === "hindbrain";
}

export function filterCortexTriangles(cortexMesh, baseIndices, regionIds, regionKeys, lhTriCount, st, prevKey) {
  const filterKey = `${st.soloSystem || ""}|${st.hemi}|${st.isolatedRegionId || ""}|${[...st.hiddenRegionIds].sort().join(",")}|${st.layers.cortex}`;
  if (filterKey === prevKey) return prevKey;
  if (st.soloSystem && st.soloSystem !== "whole") {
    cortexMesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(0), 1));
    return filterKey;
  }
  if (st.soloSystem !== "whole") {
    cortexMesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(baseIndices), 1));
    return filterKey;
  }
  const indices = [];
  for (let i = 0; i < baseIndices.length; i += 3) {
    const tri = i / 3;
    const code = regionKeys.get(regionIds[baseIndices[i]]);
    const inHemi = st.hemi === "both" || (st.hemi === "lh" && tri < lhTriCount) || (st.hemi === "rh" && tri >= lhTriCount);
    const vis = !!st.layers.cortex && (st.isolatedRegionId !== null ? code === st.isolatedRegionId : !(code && st.hiddenRegionIds.has(code)));
    if (vis && inHemi) indices.push(baseIndices[i], baseIndices[i + 1], baseIndices[i + 2]);
  }
  cortexMesh.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(indices), 1));
  return filterKey;
}

export function applyStructureColors(entry, activeCode, soloSystem) {
  const colors = entry.mesh.geometry.getAttribute("color");
  if (!colors) return;
  const src = soloSystem && entry.soloColors ? entry.soloColors : entry.baseColors;
  colors.array.set(src);
  if (activeCode) {
    let hasMatch = false;
    for (const k of entry.regionKeys.values()) { if (k === activeCode) { hasMatch = true; break; } }
    if (hasMatch) {
      for (let v = 0; v < entry.regionIds.length; v++) {
        const key = entry.regionKeys.get(entry.regionIds[v]);
        const r = src[v * 3], g = src[v * 3 + 1], b = src[v * 3 + 2];
        if (key === activeCode) {
          const ao = Math.min(1.25, Math.max(0.45, 0.55 + Math.max(r, g, b) * 0.95));
          colors.array[v * 3] = Math.min(1, 0.98 * ao);
          colors.array[v * 3 + 1] = Math.min(1, 0.52 * ao);
          colors.array[v * 3 + 2] = Math.min(1, 0.05 * ao);
        } else {
          const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
          colors.array[v * 3] = r * 0.28 + luma * 0.36;
          colors.array[v * 3 + 1] = g * 0.28 + luma * 0.36;
          colors.array[v * 3 + 2] = b * 0.28 + luma * 0.36;
        }
      }
    }
  }
  colors.needsUpdate = true;
}

export function applyRigidExplosions(ctx) {
  const { cortexMesh, basePositions, explodeData, cortexData, structureEntries, deepEntries, explode, selectedExplode, selectedRegion, soloSystem } = ctx;
  const selCode = selectedRegion?.code || null;
  const selGroup = selectedRegion?.group || null;

  if (basePositions && explodeData?.dirs) {
    const posAttr = cortexMesh.geometry.getAttribute("position");
    const arr = posAttr.array;
    const dist = explode * 0.30;
    const selId = selGroup === "cortex"
      ? [...(cortexData?.atlases?.allen?.regionsById?.values() || [])].find((r) => r.code === selCode)?.id
      : null;
    const selDir = selId != null ? explodeData.regionDirs.get(selId) : null;
    const ids = cortexData?.atlases?.allen?.regionIds;
    const dirs = explodeData.dirs;
    for (let v = 0; v < arr.length / 3; v++) {
      const i = v * 3;
      const pull = selDir && ids?.[v] === selId ? selectedExplode * 0.22 : 0;
      arr[i] = basePositions[i] + dist * dirs[i] + (pull ? pull * selDir[0] : 0);
      arr[i + 1] = basePositions[i + 1] + dist * dirs[i + 1] + (pull ? pull * selDir[1] : 0);
      arr[i + 2] = basePositions[i + 2] + dist * dirs[i + 2] + (pull ? pull * selDir[2] : 0);
    }
    posAttr.needsUpdate = true;
  }

  for (const entry of structureEntries) {
    const posAttr = entry.mesh.geometry.getAttribute("position");
    const arr = posAttr.array;
    const base = entry.basePositions;
    const selId = selCode ? [...entry.regionsById.values()].find((r) => r.code === selCode)?.id : null;
    for (let v = 0; v < entry.regionIds.length; v++) {
      const rid = entry.regionIds[v];
      const eVec = entry.regionExplodeVecs.get(rid);
      const uDir = rid === selId ? entry.regionUnitDirs.get(rid) : null;
      const i = v * 3;
      const ex = eVec ? explode * eVec[0] : 0, ey = eVec ? explode * eVec[1] : 0, ez = eVec ? explode * eVec[2] : 0;
      const sx = uDir ? selectedExplode * 0.20 * uDir[0] : 0;
      const sy = uDir ? selectedExplode * 0.20 * uDir[1] : 0;
      const sz = uDir ? selectedExplode * 0.20 * uDir[2] : 0;
      arr[i] = base[i] + ex + sx;
      arr[i + 1] = base[i + 1] + ey + sy;
      arr[i + 2] = base[i + 2] + ez + sz;
    }
    posAttr.needsUpdate = true;
  }

  const isSoloSub = !!soloSystem && soloSystem !== "whole";
  const hb = cortexMesh?.userData?.hindbrainMesh;
  if (hb) hb.position.set(0, isSoloSub ? 0 : -explode * 0.14, isSoloSub ? 0 : -explode * 0.12);
  for (const e of deepEntries) {
    if (isSoloSub) e.mesh.position.set(0, 0, 0);
    else if (e.gid === "limbic") e.mesh.position.set(0, -explode * 0.04, explode * 0.04);
    else if (e.gid === "ventricles_cc") e.mesh.position.set(0, explode * 0.05, 0);
    else e.mesh.position.set(0, 0, 0);
  }
}

export function highlightCorticalRegion(cortexMesh, cortexData, selectedRegion) {
  const selAtlasId = selectedRegion?.group === "cortex"
    ? [...(cortexData?.atlases?.allen?.regionsById?.values() || [])].find((r) => r.code === selectedRegion.code)?.id
    : null;
  const cortexColors = cortexMesh?.geometry.getAttribute("color");
  if (selAtlasId == null || !cortexColors) return;
  const ids = cortexData.atlases.allen.regionIds;
  for (let v = 0; v < ids.length; v++) {
    if (ids[v] !== selAtlasId) continue;
    cortexColors.array[v * 3] = 1.0;
    cortexColors.array[v * 3 + 1] = 0.62;
    cortexColors.array[v * 3 + 2] = 0.08;
  }
  cortexColors.needsUpdate = true;
}
