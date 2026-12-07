export const ANATOMY_GROUPS = [
  ["cortex", "皮层脑回"],
  ["limbic", "边缘与情绪记忆系统"],
  ["thalamus_bg", "丘脑与基底节"],
  ["ventricles_cc", "胼胝体与脑室"],
  ["cerebellum", "小脑"],
  ["midbrain", "中脑"],
  ["brainstem", "脑桥与延髓"],
];

const HEMISPHERE_LABELS = { lh: "左", rh: "右", both: "双侧" };

export function createAnatomyStructureBrowser({ onSelect, onToggle, onIsolate, isVisible, isGroupVisible, toggleGroup }) {
  const list = document.getElementById("anatomy-structure-list");
  const detail = document.getElementById("anatomy-structure-detail");
  let selectedRegion = null;

  function render(regions) {
    list.replaceChildren();
    const groups = new Map(ANATOMY_GROUPS.map(([id, name]) => [id, { name, regions: [] }]));
    for (const region of regions) groups.get(region.group)?.regions.push(region);

    const title = document.getElementById("anatomy-browser-title");
    title.textContent = `整体脑结构 · ${regions.length}`;
    for (const [id, group] of groups) {
      const section = document.createElement("details");
      section.className = "anat-structure-group";
      const summary = document.createElement("summary");
      summary.className = "anat-group-header";
      const titleSpan = document.createElement("span");
      titleSpan.className = "anat-group-title";
      titleSpan.textContent = `${group.name} · ${group.regions.length}`;
      summary.appendChild(titleSpan);
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      toggle.dataset.group = id;
      toggle.checked = isGroupVisible(id);
      toggle.title = `显示或隐藏${group.name}`;
      toggle.setAttribute("aria-label", `显示${group.name}`);
      toggle.addEventListener("click", (event) => event.stopPropagation());
      toggle.addEventListener("change", () => toggleGroup(id));
      summary.appendChild(toggle);
      section.appendChild(summary);

      for (const region of group.regions) {
        const row = document.createElement("div");
        row.className = "anat-structure-row";
        row.dataset.structureKey = region.code;
        row.dataset.group = region.group;
        row.dataset.search = `${region.name || ""} ${region.name_en || ""} ${region.code || ""} ${region.group_name || ""}`.toLocaleLowerCase();
        const select = document.createElement("button");
        select.className = "anat-structure-name";
        select.textContent = `${region.name || "名称不可用"} · ${HEMISPHERE_LABELS[region.hemi] || "侧别未知"}`;
        select.addEventListener("click", () => onSelect(region));
        const visible = document.createElement("input");
        visible.type = "checkbox";
        visible.dataset.structureKey = region.code;
        visible.dataset.group = region.group;
        visible.checked = isVisible(region);
        visible.title = "显示或隐藏结构";
        visible.setAttribute("aria-label", `显示${region.name || region.code}`);
        visible.addEventListener("change", () => onToggle(region, visible.checked));
        const isolate = document.createElement("button");
        isolate.className = "anat-isolate";
        isolate.textContent = "单看";
        isolate.title = "仅显示这个结构";
        isolate.addEventListener("click", () => onIsolate(region));
        row.append(select, visible, isolate);
        section.appendChild(row);
      }
      list.appendChild(section);
    }
  }

  function select(region) {
    selectedRegion = region;
    list.querySelectorAll(".anat-structure-row").forEach((row) => {
      row.classList.toggle("selected", row.dataset.structureKey === region?.code);
    });
    detail.replaceChildren();
    if (!region) {
      appendText(detail, "atlas-detail-empty", "选择结构查看来源标签与科普说明");
      return;
    }
    appendText(detail, "anat-detail-title", region.name || "结构名称不可用");
    appendText(detail, "anat-detail-meta", [region.name_en, region.group_name, HEMISPHERE_LABELS[region.hemi] ? `${HEMISPHERE_LABELS[region.hemi]}半球` : "侧别未知"].filter(Boolean).join(" · "));
    appendText(detail, "anat-detail-source", `模型标签：${region.code || "不可用"}`);
    appendText(detail, "anat-detail-description", region.func || "来源模型未提供科普说明");
  }

  function sync() {
    list.querySelectorAll(".anat-structure-row input").forEach((checkbox) => {
      const row = checkbox.closest(".anat-structure-row");
      checkbox.checked = isVisible({ code: checkbox.dataset.structureKey, group: row?.dataset.group });
    });
    list.querySelectorAll(".anat-group-header input[data-group]").forEach((checkbox) => {
      checkbox.checked = isGroupVisible(checkbox.dataset.group);
    });
  }

  const search = document.getElementById("anatomy-search");
  search.addEventListener("input", () => {
    const query = search.value.trim().toLocaleLowerCase();
    list.querySelectorAll(".anat-structure-row").forEach((row) => {
      row.classList.toggle("hidden", !!query && !row.dataset.search.includes(query));
    });
    list.querySelectorAll(".anat-structure-group").forEach((group) => {
      group.open = !!query && !!group.querySelector(".anat-structure-row:not(.hidden)");
      group.classList.toggle("hidden", !!query && !group.querySelector(".anat-structure-row:not(.hidden)"));
    });
  });

  return {
    render,
    select,
    sync,
    clearSearch() {
      search.value = "";
      search.dispatchEvent(new Event("input"));
    },
  };
}

function appendText(parent, className, value) {
  const node = document.createElement("div");
  node.className = className;
  node.textContent = value;
  parent.appendChild(node);
}
