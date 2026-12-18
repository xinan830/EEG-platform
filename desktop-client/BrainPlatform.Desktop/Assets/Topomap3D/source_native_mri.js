// Display projection only. The landmark fit and individual solver run in Python.
const templateHash = "dbbd4542823c1e2b12265c9b7e3cf959ee02ff7829bbf05cdcfbecc0013a00fa";
const hashPattern = /^[a-f0-9]{64}$/;
const determinant = ([[a,b,c],[d,e,f],[g,h,i]]) => a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g);

export function readRegistration(link, digest) {
  const a = link?.affine;
  if (link?.format !== "mri-landmark-affine-v1" || link.direction !== "MNI152_to_scanner_RAS_mm" ||
      link.reviewed !== true || !hashPattern.test(digest) || !hashPattern.test(link.landmarks_sha256) ||
      link.mri_sha256 !== digest || link.template_sha256 !== templateHash ||
      !Number.isFinite(link.max_error_mm) || link.max_error_mm < 0 || link.max_error_mm > 5 ||
      !Array.isArray(a) || a.length !== 4 ||
      !a.every(row => Array.isArray(row) && row.length === 4 && row.every(Number.isFinite)) ||
      a[3].join(",") !== "0,0,0,1" || determinant(a) <= 0)
    throw new Error("配准记录无效、方向错误或不属于当前 MRI");
  const rows = a.slice(0, 3);
  // Check singular-value limits via positive definiteness of the shifted Gram matrices.
  for (const [sign, bound] of [[1, 0.65**2 - 1e-8], [-1, 1.5**2 + 1e-8]]) {
    const m = rows.map((r,i) => rows.map((s,j) =>
      sign * (r[0]*s[0]+r[1]*s[1]+r[2]*s[2] - (i===j ? bound : 0))));
    if (!(m[0][0] > 0 && m[0][0]*m[1][1] > m[0][1]**2 && determinant(m) > 0))
      throw new Error("配准尺度异常");
  }
  return point => rows.map(r => r[0]*point[0]+r[1]*point[1]+r[2]*point[2]+r[3]);
}

async function fileHash(file) {
  const bytes = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
}

export function createNativeMri({ mode, linkInput, panel, current, caption, host, quality }) {
  let metrics = "";
  function status(text, warning = false) {
    if (!quality) return;
    quality.textContent = text;
    quality.dataset.warning = String(warning);
  }
  let file, projection, result, pending, digest, boundSnapshot;
  let revision = 0;
  function clear() {
    revision++;
    metrics = "";
    status("");
    if (pending) host?.postMessage({ type: "cancelIndividual", id: pending });
    projection = result = pending = boundSnapshot = null;
    if (mode) mode.value = "browse";
  }
  function replace(volume) {
    clear();
    file = volume;
    digest = null;
    mode?.classList.toggle("hidden", !volume);
    if (volume && mode && host && panel()?.registrationInput && current()?.snapshot) start(null, true);
  }
  function browse(message) {
    clear();
    panel()?.resetNative?.();
    status("未定位 · 仅浏览", true);
    if (caption) caption.textContent = message || "本地 MRI（未配准，仅浏览）";
  }
  function sync() {
    const target = current();
    if (!file || !target) return false;
    if (boundSnapshot && boundSnapshot !== target.snapshot) {
      browse("分析输入已变化，请重新选择配准或个体重算");
      return false;
    }
    if (projection) {
      const located = panel().jumpNative(projection(target.mni152Mm), "配准展示 · " +
        (mode.value === "auto" ? "自动近似，需核对左右 · " : "") + "模板估计（非个体求解） · " + target.label);
      status((located ? "模板映射" : "未定位") + metrics, !located);
      return located;
    }
    if (result) {
      const peak = target.index === -2 ? result.rms : target.index === -1 ? result.mean : result.frames[target.index];
      if (!peak) {
        browse("当前帧没有有效个体峰值");
        return false;
      }
      const label = target.index === -2 ? "整窗 RMS" : target.index === -1 ? "整窗 Mean" : peak.time_s.toFixed(3)+" s";
      return panel().jumpNative(peak.position_mm, "个体 sLORETA（研究） · " + label + " · " +
        peak.hemi.toUpperCase() + " · " + peak.value.toFixed(3) + "（无量纲）");
    }
    return false;
  }
  async function start(link, auto = false) {
    clear();
    const rev = revision;
    if (!file) return;
    boundSnapshot = current()?.snapshot;
    panel().resetNative();
    mode.value = auto ? "auto" : link ? "registered" : "individual";
    status(auto ? "正在配准…" : link ? "正在校验…" : "个体重算中…");
    caption.textContent = "正在校验当前影像…";
    try {
      const hash = digest || await fileHash(file);
      if (rev !== revision) return;
      if (boundSnapshot !== current()?.snapshot) throw new Error("分析输入已变化，请重试");
      digest = hash;
      if (auto) {
        if (!host || !boundSnapshot) throw new Error("请刷新桌面源定位");
        caption.textContent = "正在本机配准 T1… 切回仅浏览可取消";
        const grid = { ...panel().registrationInput(file), digest, template_sha256:templateHash };
        pending = crypto.randomUUID();
        host.postMessage({type:"registerMri",id:pending,snapshot:boundSnapshot,digest,grid});
      } else if (link) {
        if (link.size > 32768) throw new Error("请使用配准 JSON 文件");
        const data = JSON.parse(await link.text());
        if (rev !== revision) return;
        projection = readRegistration(data, hash);
        metrics = " · 标志点最大残差 " + data.max_error_mm.toFixed(1) + " mm";
        sync();
      } else {
        if (!host || !boundSnapshot) throw new Error("请在桌面端完成本次录音分析");
        if (!/\.mgz$/i.test(file.name)) throw new Error("个体重算需加载已建模的 FreeSurfer T1.mgz");
        pending = crypto.randomUUID();
        caption.textContent = "正在验证个体模型并重算… 切回仅浏览可取消";
        host.postMessage({ type: "solveIndividual", id: pending, digest, snapshot: boundSnapshot });
      }
    } catch (err) {
      if (rev === revision) browse("仅浏览 · " + (err instanceof SyntaxError ? "配准文件格式错误" : err.message));
    }
  }
  mode?.addEventListener("change", () => {
    if (mode.value === "registered") {
      browse("请选择与本地 MRI 匹配的配准 JSON");
      linkInput.value = "";
      linkInput.click();
    } else if (mode.value === "auto") start(null,true);
    else if (mode.value === "individual") start(null);
    else browse();
  });
  linkInput?.addEventListener("change", () => {
    if (linkInput.files[0]) start(linkInput.files[0]);
  });
  function receive(msg) {
    if (!pending || msg.id !== pending) return;
    pending = null;
    if (mode.value === "auto") {
      const r = msg.result, a = r?.affine;
      if (r?.version !== "t1-ras-ncc-v1" || r.digest !== digest ||
          msg.snapshot !== boundSnapshot || boundSnapshot !== current()?.snapshot ||
          !(Number.isFinite(r.score) && r.score >= .48 && r.score <= 1.000001 &&
            Number.isFinite(r.coverage) && r.coverage >= .985 && r.coverage <= 1) ||
          !Array.isArray(a) || a.length !== 4 || a.some(row=>!Array.isArray(row) ||
            row.length !== 4 || !row.every(Number.isFinite)) || !(determinant(a)>0)) {
        browse("仅浏览 · " + (msg.error || "配准校验未通过"));
        return;
      }
      metrics = " · 相关 " + r.score.toFixed(3) + " · 范围覆盖 " + (100*r.coverage).toFixed(1) + "%";
      projection = point => a.slice(0,3).map(row => row[0]*point[0]+row[1]*point[1]+row[2]*point[2]+row[3]);
      sync();
      return;
    }
    if (!msg.result || msg.result.mri_sha256 !== digest || msg.snapshot !== boundSnapshot ||
        msg.snapshot !== current()?.snapshot) {
      browse("仅浏览 · " + (msg.error || "个体求解与当前输入不匹配"));
      return;
    }
    result = msg.result;
    status("个体重算 · 研究");
    sync();
  }
  return { replace, sync, receive, close: () => { if (pending || mode?.value === "individual" || (["auto","registered"].includes(mode?.value) && !projection)) browse(); } };
}
