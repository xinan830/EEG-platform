import * as THREE from "./vendor/three.module.min.js";
import { srgbToLinear } from "./colormaps.js";
import { decodeB64, ensureOutwardNormals } from "./scalp_cortex_meshes.js";
import { hexToRgb01 } from "./anatomy_mesh_ops.js";

function normalizeVec(dx, dy, dz, fb = [0, 1, 0]) {
  const len = Math.hypot(dx, dy, dz);
  return len > 1e-6 ? [dx / len, dy / len, dz / len] : fb;
}

/**
 * Native fsaverage Desikan-Killiany (68 cortical regions) renderer:
 * - Preserves continuous fsaverage smooth normals before unwelding per region
 * - Supports tear-free concentric explosion + single-region pull-out
 * - Supports bidirectional hover/click highlighting & nearby electrode lookup
 */
export function createDkCortexLayer(rootGroup, statusEl) {
  let mesh = null;
  let atlas = null;
  let cortexData = null;
  let basePositions = null;
  let unweldRegionIds = null;
  let regionDirs = new Map();
  let lastColorKey = "";
  let lastExplodeKey = "";
  let requested = false;
  let loadError = null;

  function setPayload(payload, mapPoint) {
    dispose();
    if (payload?.model_id !== "fsaverage-ico5-pial-gnm" || !payload?.atlases?.dk || typeof mapPoint !== "function") {
      throw new Error("响应缺少 fsaverage ico-5 皮层或 DK-68 图谱。");
    }

    const rawVerts = decodeB64(payload.vertices_f32_b64, Float32Array);
    const rawTris = decodeB64(payload.triangles_i32_b64, Int32Array);
    const rawSulc = decodeB64(payload.sulc_f32_b64, Float32Array);
    const dkMeta = payload.atlases.dk;
    const rawIds = decodeB64(dkMeta.vertex_region_ids_i16_b64, Int16Array);
    if (rawVerts.length !== payload.vertex_count * 3 || rawTris.length !== payload.triangle_count * 3
        || rawSulc.length !== payload.vertex_count || rawIds.length !== payload.vertex_count
        || payload.vertex_count !== 20484 || payload.triangle_count !== 40960) {
      throw new Error("fsaverage 顶点、三角面或 DK 标签数量与模型契约不一致。");
    }
    if (dkMeta.regions.filter((region) => region.id > 0).length !== 68) {
      throw new Error("DK 图谱必须包含左右半球各 34 个皮层区。");
    }
    for (const index of rawTris) {
      if (index < 0 || index >= payload.vertex_count) throw new Error("fsaverage 三角面包含越界顶点索引。");
    }
    for (const regionId of rawIds) {
      if (regionId < 0 || regionId > 68) throw new Error("DK 顶点标签超出 68 区图谱范围。");
    }
    const regionsById = new Map(dkMeta.regions.map((r) => [r.id, r]));

    const origCount = rawVerts.length / 3;
    const origNormVerts = new Float32Array(rawVerts.length);
    for (let i = 0; i < origCount; i++) {
      const [x, y, z] = mapPoint(rawVerts[i * 3], rawVerts[i * 3 + 1], rawVerts[i * 3 + 2]);
      origNormVerts[i * 3] = x; origNormVerts[i * 3 + 1] = y; origNormVerts[i * 3 + 2] = z;
    }

    const tmpGeom = new THREE.BufferGeometry();
    tmpGeom.setAttribute("position", new THREE.BufferAttribute(origNormVerts, 3));
    const origIdx = new Uint32Array(rawTris);
    tmpGeom.setIndex(new THREE.BufferAttribute(origIdx, 1));
    ensureOutwardNormals(tmpGeom, origIdx, 20);
    const origNorms = tmpGeom.getAttribute("normal").array;

    // Unweld vertices by (origVert, triRegionId) so 68 cortical regions explode cleanly without tearing
    const keyMap = new Map();
    const uPos = [], uNorm = [], uSulc = [], uRids = [], uIdx = [];
    let uCount = 0;
    for (let t = 0; t < origIdx.length; t += 3) {
      const ia = origIdx[t], ib = origIdx[t + 1], ic = origIdx[t + 2];
      const ra = rawIds[ia], rb = rawIds[ib], rc = rawIds[ic];
      const triRid = ra === rb || ra === rc ? ra : (rb === rc ? rb : ra);
      for (const v of [ia, ib, ic]) {
        const key = v * 256 + triRid;
        let uv = keyMap.get(key);
        if (uv === undefined) {
          uv = uCount++;
          keyMap.set(key, uv);
          uPos.push(origNormVerts[v * 3], origNormVerts[v * 3 + 1], origNormVerts[v * 3 + 2]);
          uNorm.push(origNorms[v * 3], origNorms[v * 3 + 1], origNorms[v * 3 + 2]);
          uSulc.push(rawSulc[v]);
          uRids.push(triRid);
        }
        uIdx.push(uv);
      }
    }
    tmpGeom.dispose();

    basePositions = new Float32Array(uPos);
    unweldRegionIds = new Int16Array(uRids);

    // Compute per-region rigid outward directions (0.65 lobe + 0.35 region offset from lobe)
    let cx = 0, cy = 0, cz = 0;
    for (let i = 0; i < uCount; i++) { cx += basePositions[i * 3]; cy += basePositions[i * 3 + 1]; cz += basePositions[i * 3 + 2]; }
    cx /= Math.max(1, uCount); cy /= Math.max(1, uCount); cz /= Math.max(1, uCount);

    const regSums = new Map(), regCnts = new Map(), lobeSums = new Map(), lobeCnts = new Map();
    for (let i = 0; i < uCount; i++) {
      const rid = unweldRegionIds[i];
      if (!rid) continue;
      const lobe = regionsById.get(rid)?.lobe || "";
      let rs = regSums.get(rid); if (!rs) { rs = [0, 0, 0]; regSums.set(rid, rs); regCnts.set(rid, 0); }
      rs[0] += basePositions[i * 3]; rs[1] += basePositions[i * 3 + 1]; rs[2] += basePositions[i * 3 + 2];
      regCnts.set(rid, regCnts.get(rid) + 1);
      if (lobe) {
        let ls = lobeSums.get(lobe); if (!ls) { ls = [0, 0, 0]; lobeSums.set(lobe, ls); lobeCnts.set(lobe, 0); }
        ls[0] += basePositions[i * 3]; ls[1] += basePositions[i * 3 + 1]; ls[2] += basePositions[i * 3 + 2];
        lobeCnts.set(lobe, lobeCnts.get(lobe) + 1);
      }
    }
    const lobeCtrs = new Map([...lobeSums.entries()].map(([k, s]) => [k, [s[0] / lobeCnts.get(k), s[1] / lobeCnts.get(k), s[2] / lobeCnts.get(k)]]));
    regionDirs = new Map();
    for (const [rid, s] of regSums.entries()) {
      const c = regCnts.get(rid), rc = [s[0] / c, s[1] / c, s[2] / c];
      const lc = lobeCtrs.get(regionsById.get(rid)?.lobe);
      if (lc) {
        const lDir = normalizeVec(lc[0] - cx, lc[1] - cy, lc[2] - cz);
        const rDir = normalizeVec(rc[0] - lc[0], rc[1] - lc[1], rc[2] - lc[2]);
        regionDirs.set(rid, normalizeVec(lDir[0] * 0.65 + rDir[0] * 0.35, lDir[1] * 0.65 + rDir[1] * 0.35, lDir[2] * 0.65 + rDir[2] * 0.35));
      } else {
        regionDirs.set(rid, normalizeVec(rc[0] - cx, rc[1] - cy, rc[2] - cz));
      }
    }

    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(new Float32Array(basePositions), 3));
    geom.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(uNorm), 3));
    geom.setAttribute("color", new THREE.BufferAttribute(new Float32Array(uCount * 3), 3));
    geom.setIndex(new THREE.BufferAttribute(new Uint32Array(uIdx), 1));

    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.38, metalness: 0.03 });
    mesh = new THREE.Mesh(geom, mat);
    mesh.renderOrder = 2;
    mesh.visible = false;
    rootGroup.add(mesh);

    atlas = { ...dkMeta, regionIds: unweldRegionIds, regionsById };
    cortexData = { normVerts: basePositions, sulc: new Float32Array(uSulc), vCount: uCount, atlases: { dk: atlas } };
    lastColorKey = "";
    lastExplodeKey = "";
  }

  function recolor(hoveredId, pinnedId) {
    if (!mesh || !atlas || !cortexData) return;
    const key = `${hoveredId}|${pinnedId}`;
    if (key === lastColorKey) return;
    lastColorKey = key;

    const activeId = hoveredId > 0 ? hoveredId : (pinnedId > 0 ? pinnedId : -1);
    const { sulc, vCount } = cortexData;
    const arr = mesh.geometry.getAttribute("color").array;
    const rgbTable = new Map(atlas.regions.map((r) => [r.id, hexToRgb01(r.color)]));

    for (let i = 0; i < vCount; i++) {
      const rid = unweldRegionIds[i];
      const base = rgbTable.get(rid) || [0.78, 0.82, 0.88];
      const ao = 1.0 - 0.38 * Math.max(0, Math.min(1, (sulc[i] + 0.18) * 0.60));
      let r = base[0] * ao, g = base[1] * ao, b = base[2] * ao;
      if (activeId > 0) {
        if (rid === activeId) {
          r = Math.min(1, r * 1.18 + 0.08); g = Math.min(1, g * 1.18 + 0.08); b = Math.min(1, b * 1.18 + 0.08);
        } else {
          const luma = 0.299 * r + 0.587 * g + 0.114 * b;
          r = r * 0.34 + luma * 0.56; g = g * 0.34 + luma * 0.56; b = b * 0.34 + luma * 0.56;
        }
      }
      arr[i * 3] = srgbToLinear(r); arr[i * 3 + 1] = srgbToLinear(g); arr[i * 3 + 2] = srgbToLinear(b);
    }
    mesh.geometry.getAttribute("color").needsUpdate = true;
  }

  function setExplosion(explode, selectedExplode, pinnedId) {
    if (!mesh || !basePositions || !unweldRegionIds) return;
    const key = `${explode}|${selectedExplode}|${pinnedId}`;
    if (key === lastExplodeKey) return;
    lastExplodeKey = key;

    const posAttr = mesh.geometry.getAttribute("position");
    const arr = posAttr.array;
    for (let i = 0; i < unweldRegionIds.length; i++) {
      const rid = unweldRegionIds[i];
      const dir = regionDirs.get(rid);
      const dist = dir ? explode * 0.28 + (rid === pinnedId ? selectedExplode * 0.22 : 0) : 0;
      const vi = i * 3;
      arr[vi] = basePositions[vi] + (dir ? dir[0] * dist : 0);
      arr[vi + 1] = basePositions[vi + 1] + (dir ? dir[1] * dist : 0);
      arr[vi + 2] = basePositions[vi + 2] + (dir ? dir[2] * dist : 0);
    }
    posAttr.needsUpdate = true;
  }

  function dispose() {
    if (!mesh) return;
    rootGroup.remove(mesh);
    mesh.geometry.dispose();
    mesh.material.dispose();
    mesh = null; atlas = null; cortexData = null; basePositions = null; unweldRegionIds = null;
  }

  function request() {
    if (mesh || requested || loadError) return;
    if (!window.chrome?.webview) {
      loadError = "三维脑模型通信不可用，请重新打开此视图。";
      return;
    }
    requested = true;
    window.chrome.webview.postMessage({ type: "requestCortexModel", model: "fsaverage" });
  }

  function load(payload, mapPoint) {
    try {
      setPayload(payload, mapPoint);
      loadError = null;
      requested = false;
      return null;
    } catch (error) {
      dispose();
      requested = false;
      loadError = `fsaverage·DK-68 模型校验失败：${error.message || error}`;
      return loadError;
    }
  }

  function showStatus(active) {
    if (!active) { statusEl.classList.add("hidden"); return; }
    statusEl.textContent = loadError || "正在加载 fsaverage · Desikan–Killiany 皮层模型...";
    statusEl.classList.toggle("hidden", !!mesh);
  }

  return {
    load,
    request,
    showStatus,
    setError(message) { requested = false; loadError = `fsaverage·DK-68 模型加载失败：${message || "未知错误"}`; },
    retry() { loadError = null; requested = false; },
    recolor,
    setExplosion,
    setVisible: (v) => { if (mesh) mesh.visible = !!v; },
    isLoaded: () => !!mesh,
    getMesh: () => mesh,
    getAtlas: () => atlas,
    getCortexData: () => cortexData,
    dispose,
  };
}
