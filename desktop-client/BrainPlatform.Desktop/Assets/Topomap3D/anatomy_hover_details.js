import * as THREE from "./vendor/three.module.min.js";

const HEMISPHERE_LABELS = { lh: "左半球", rh: "右半球", both: "双侧" };
const regionCentroidsByCortex = new WeakMap();

export function appendText(parent, className, text) {
  const element = document.createElement("div");
  if (className) element.className = className;
  element.textContent = text;
  parent.appendChild(element);
  return element;
}

function formatFieldValue(value, rawUnit, displayUnit) {
  return rawUnit === "ratio"
    ? `${(value * 100).toFixed(2)}%`
    : `${Number(value).toPrecision(4)} ${displayUnit || ""}`.trim();
}

function getRegionCentroid(cortexData, atlas, regionId) {
  let atlasCache = regionCentroidsByCortex.get(cortexData);
  if (!atlasCache) {
    atlasCache = new Map();
    regionCentroidsByCortex.set(cortexData, atlasCache);
  }
  const cacheKey = `${atlas.id}:${regionId}`;
  if (atlasCache.has(cacheKey)) return atlasCache.get(cacheKey);

  const center = new THREE.Vector3();
  let count = 0;
  for (let i = 0; i < atlas.regionIds.length; i++) {
    if (atlas.regionIds[i] !== regionId) continue;
    center.x += cortexData.normVerts[i * 3];
    center.y += cortexData.normVerts[i * 3 + 1];
    center.z += cortexData.normVerts[i * 3 + 2];
    count++;
  }
  const result = count > 0 ? center.multiplyScalar(1 / count) : null;
  atlasCache.set(cacheKey, result);
  return result;
}

function getNearbyFieldElectrodes(atlas, cortexData, regionId, electrodes, limit) {
  if (!cortexData || !atlas?.regionIds || !Array.isArray(electrodes)) return [];
  const center = getRegionCentroid(cortexData, atlas, regionId);
  if (!center) return [];
  return electrodes.filter((e) => e.pos && Number.isFinite(e.value))
    .map((e) => ({ electrode: e, distance: center.distanceToSquared(e.pos) }))
    .sort((a, b) => a.distance - b.distance)
    .slice(0, limit)
    .map(({ electrode }) => electrode);
}

export function showAnatomyHoverTooltip({
  tooltip, ev, rect, cortexMesh, cortexData, atlasId, soloSystem,
  hoveredId, raycaster, elecs, scaleInfo, hasVisibleDeep, pickDeep,
  onCorticalHoverChanged, onStructureHoverChanged,
}) {
  if ((!soloSystem || soloSystem === "whole") && atlasId && cortexMesh) {
    const hits = raycaster.intersectObject(cortexMesh, false);
    const atlas = hits.length > 0 && hits[0].face ? cortexData.atlases[atlasId] : null;
    const rid = atlas?.regionIds?.[hits[0]?.face?.a] ?? 0;
    const info = rid > 0 ? atlas?.regionsById?.get(rid) : null;
    if (info) {
      onStructureHoverChanged?.(null);
      if (hoveredId !== rid) onCorticalHoverChanged(rid);
      tooltip.replaceChildren();
      appendText(tooltip, "", info.name || "脑区名称不可用");
      appendText(tooltip, "sub", [info.name_en, info.lobe].filter(Boolean).join(" · "));
      if (info.func) appendText(tooltip, "func", info.func);
      const nearby = getNearbyFieldElectrodes(atlas, cortexData, rid, elecs, 1)[0];
      if (nearby) {
        appendText(tooltip, "eeg", `邻近电极场值 ${nearby.label} · ${formatFieldValue(nearby.value, scaleInfo?.rawUnit, scaleInfo?.unit)}`);
      }
      tooltip.style.display = "block";
      tooltip.style.left = `${Math.min(rect.width - 260, ev.clientX - rect.left + 14)}px`;
      tooltip.style.top = `${Math.max(10, ev.clientY - rect.top - 12)}px`;
      return;
    }
  }

  if (hoveredId !== -1) onCorticalHoverChanged(-1);
  const deep = (soloSystem || hasVisibleDeep()) ? pickDeep(raycaster) : null;
  onStructureHoverChanged?.(deep?.code || null);
  if (!deep) {
    tooltip.style.display = "none";
    return;
  }
  tooltip.replaceChildren();
  appendText(tooltip, "", deep.name || "结构名称不可用");
  appendText(tooltip, "sub", [deep.name_en, deep.group_name, HEMISPHERE_LABELS[deep.hemi]].filter(Boolean).join(" · "));
  if (deep.func) appendText(tooltip, "func", deep.func);
  tooltip.style.display = "block";
  tooltip.style.left = `${Math.min(rect.width - 260, ev.clientX - rect.left + 14)}px`;
  tooltip.style.top = `${Math.max(10, ev.clientY - rect.top - 12)}px`;
}

export function renderPinnedRegionDetails({
  panel, atlas, regionId, cortexData, electrodes, scaleInfo, windowText, hasRealField, soloSystem, soloStructure,
}) {
  if (!panel) return;
  panel.replaceChildren();

  if (soloSystem && (soloSystem !== "whole" || soloStructure || regionId < 0)) {
    if (!soloStructure) {
      appendText(panel, "atlas-detail-empty", "悬停或点击列表 / 3D 结构查看高亮与科普说明");
      return;
    }
    appendText(panel, "atlas-detail-name", soloStructure.name || "结构名称不可用");
    appendText(panel, "atlas-detail-meta", [
      soloStructure.name_en,
      soloStructure.group_name,
      HEMISPHERE_LABELS[soloStructure.hemi] || "侧别未知",
    ].filter(Boolean).join(" · "));
    appendText(panel, "atlas-detail-window", `模型标签：${soloStructure.code || "不可用"}`);
    appendText(panel, "atlas-detail-note", soloStructure.func || "来源模型未提供科普说明");
    return;
  }

  if (regionId < 0) {
    appendText(panel, "atlas-detail-empty", "选择脑区查看详情");
    return;
  }
  const info = atlas?.regionsById?.get(regionId);
  if (!info) {
    appendText(panel, "atlas-detail-empty", "脑区信息不可用");
    appendText(panel, "atlas-detail-heading", "邻近头皮电极场值");
    appendText(panel, "atlas-detail-empty", "当前窗口无可用数据");
    return;
  }
  appendText(panel, "atlas-detail-name", info.name || "脑区名称不可用");
  appendText(panel, "atlas-detail-meta", [
    info.name_en,
    info.lobe,
    HEMISPHERE_LABELS[info.hemi] || "侧别未知",
  ].filter(Boolean).join(" · "));
  appendText(panel, "atlas-detail-heading", "邻近头皮电极场值");
  if (windowText) appendText(panel, "atlas-detail-window", windowText);

  const nearest = hasRealField ? getNearbyFieldElectrodes(atlas, cortexData, regionId, electrodes, 3) : [];
  if (nearest.length === 0) {
    appendText(panel, "atlas-detail-empty", "当前窗口无可用邻近电极数据");
  } else {
    for (const electrode of nearest) {
      appendText(panel, "atlas-detail-value", `${electrode.label}  ${formatFieldValue(electrode.value, scaleInfo?.rawUnit, scaleInfo?.unit)}`);
    }
  }
  appendText(panel, "atlas-detail-note", "电极场值的空间邻近投影，不代表脑区源活动");
}

export function syncAtlasSystemsDropdown(selectId, isAllen, options, totalCount, state) {
  const wholeOpt = document.getElementById("atlas-whole-opt");
  if (wholeOpt) {
    wholeOpt.classList.toggle("hidden", !isAllen);
    if (isAllen) wholeOpt.textContent = `总体大脑结构 · ${totalCount}`;
  }
  const sysGroup = document.getElementById("atlas-systems-optgroup");
  if (!sysGroup) return;
  sysGroup.classList.toggle("hidden", !isAllen);
  if (isAllen) {
    for (const opt of options) {
      const el = sysGroup.querySelector(`option[value="${opt.value}"]`);
      if (el) el.textContent = `${opt.name} · ${opt.count}`;
    }
  } else if (state.atlasId === "whole" || state.atlasId.startsWith("sys:")) {
    state.atlasId = "allen";
    const sel = document.getElementById(selectId);
    if (sel) sel.value = "allen";
  }
}

function applyAtlasListFilter(listEl, query, lobe = "all") {
  const q = (query || "").trim().toLocaleLowerCase();
  listEl.querySelectorAll(".atlas-item").forEach((item) => {
    const matchText = !q || item.dataset.search.includes(q);
    const matchLobe = lobe === "all" || item.dataset.lobe === lobe;
    item.classList.toggle("hidden", !(matchText && matchLobe));
  });
}

export function renderAtlasLegendList({ listEl, titleEl, filterEl, lobeChipsEl, atlas, soloSys, pinnedSoloCode, pinnedRegionId, onHover, onClick }) {
  listEl.replaceChildren();
  const atlasChanged = (filterEl?.dataset.atlasId || "") !== (atlas?.id || "");
  let activeLobe = lobeChipsEl?.dataset.activeLobe || "all";
  if (atlasChanged) activeLobe = "all";

  if (lobeChipsEl) {
    const lobes = atlas && (atlas.id === "dk" || atlas.id === "allen")
      ? [...new Set(atlas.regions.filter((r) => r.id > 0 && r.lobe).map((r) => r.lobe))]
      : [];
    lobeChipsEl.classList.toggle("hidden", lobes.length === 0);
    lobeChipsEl.dataset.activeLobe = activeLobe;
    if (lobes.length > 0 && (atlasChanged || lobeChipsEl.childElementCount === 0)) {
      lobeChipsEl.replaceChildren();
      for (const [val, text] of [["all", "全部"], ...lobes.map((l) => [l, l])]) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "mini-chip" + (val === activeLobe ? " active" : "");
        chip.textContent = text;
        chip.addEventListener("click", () => {
          lobeChipsEl.dataset.activeLobe = val;
          lobeChipsEl.querySelectorAll(".mini-chip").forEach((c) => c.classList.toggle("active", c === chip));
          applyAtlasListFilter(listEl, filterEl?.value, val);
        });
        lobeChipsEl.appendChild(chip);
      }
    }
  }

  if (filterEl) {
    const showFilter = !!(atlas && atlas.regions.length > 20);
    filterEl.classList.toggle("hidden", !showFilter);
    if (atlasChanged) { filterEl.dataset.atlasId = atlas?.id || ""; filterEl.value = ""; }
    if (!filterEl.dataset.bound) {
      filterEl.dataset.bound = "1";
      filterEl.addEventListener("input", () => applyAtlasListFilter(listEl, filterEl.value, lobeChipsEl?.dataset.activeLobe || "all"));
    }
  }
  if (!atlas) return;
  titleEl.textContent = atlas.name || (atlas.id === "lobes" ? "脑叶分区" : "Allen 104 脑回分区");
  for (const r of atlas.regions) {
    if (r.id === 0) continue;
    const isActive = soloSys === "whole"
      ? (r.group === "cortex" ? r.id === pinnedRegionId : pinnedSoloCode === r.code)
      : (soloSys ? pinnedSoloCode === r.code : r.id === pinnedRegionId);
    const item = document.createElement("div");
    item.className = "atlas-item" + (isActive ? " active" : "");
    item.dataset.lobe = r.lobe || "";
    item.dataset.search = `${r.name || ""} ${r.name_en || ""} ${r.code || ""} ${r.group_name || r.lobe || ""}`.toLocaleLowerCase();
    const swatch = document.createElement("span");
    swatch.className = "atlas-swatch";
    swatch.style.background = r.color;
    const label = document.createElement("span");
    label.className = "atlas-name";
    label.title = `${r.name} (${r.name_en || ""})`;
    label.textContent = r.name;
    item.append(swatch, label);
    item.addEventListener("mouseenter", () => onHover(r));
    item.addEventListener("mouseleave", () => onHover(null));
    item.addEventListener("click", () => onClick(r));
    listEl.appendChild(item);
  }
  if (filterEl?.value || activeLobe !== "all") applyAtlasListFilter(listEl, filterEl?.value, activeLobe);
}
