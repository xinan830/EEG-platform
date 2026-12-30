"""Anonymous long/wide CSV, JSON sidecar & printable single-subject scientific report builder (G5)."""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
from typing import Any

from .scientific_report_figures import build_figures

_LEAK_PATTERNS = (
    re.compile(r"[A-Za-z]:\\"),
    re.compile(r"/Users/", re.IGNORECASE),
    re.compile(r"\bstorage[/\\]", re.IGNORECASE),
    re.compile(r"\.(?:edf|bdf)\b", re.IGNORECASE),
)

COLUMN_DICTIONARY: tuple[dict[str, str], ...] = (
    {"column": "subject_key", "unit": "id", "definition": "匿名受试者键"},
    {"column": "session_key", "unit": "id", "definition": "匿名会话键"},
    {"column": "condition_label", "unit": "label", "definition": "实验条件标签"},
    {"column": "window_key", "unit": "id", "definition": "分析时间窗键"},
    {"column": "window_digest", "unit": "sha256", "definition": "录音、导联与窗口输入身份"},
    {"column": "metric", "unit": "id", "definition": "指标标识（psd/rbp/signal_quality/comparison_ab）"},
    {"column": "channel_or_edge", "unit": "id", "definition": "通道、脑叶或集合汇总标识"},
    {"column": "band", "unit": "band", "definition": "频段标识"},
    {"column": "value", "unit": "mixed", "definition": "冻结数值（缺失/阻断留空，不补零）"},
    {"column": "unit", "unit": "unit", "definition": "物理或统计单位"},
    {"column": "effective_duration_s", "unit": "s", "definition": "实际入算有效时长"},
    {"column": "status", "unit": "code", "definition": "任务状态"},
    {"column": "missing_reason", "unit": "code", "definition": "缺失或阻断原因"},
    {"column": "input_digest", "unit": "sha256", "definition": "有效输入摘要"},
    {"column": "output_sha256", "unit": "sha256", "definition": "发布结果校验值"},
)


def assert_no_privacy_leaks(text: str, *, label: str = "export") -> None:
    """Reject exports containing local filesystem paths or raw EDF/BDF filenames."""
    for pat in _LEAK_PATTERNS:
        m = pat.search(text)
        if m:
            raise ValueError(f"隐私校验失败（{label}）：检测到疑似路径或原始文件名片段 {m.group(0)!r}")


def _fmt_val(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(v)
    return str(v)


def _public_evidence(evidence):
    if not evidence:
        return None
    result = {}
    for key, value in evidence.items():
        if key in ("a", "b"):
            result[key] = _public_evidence(value)
        elif key in ("channels", "preprocessing_id"):
            raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
            result[key + "_sha256"] = hashlib.sha256(raw).hexdigest()
        elif key in ("value_a", "value_b", "band_hz", "duration_s", "sfreq_hz", "finite_samples",
                     "grid_sha256", "mask_sha256", "start_sample", "end_sample"):
            result[key] = value
    return result


def build_scientific_report_bundle(
    *,
    batch_id: str,
    recipe_version: str,
    recipe_sha256: str,
    rows: list[dict[str, Any]],
    methods_summary: str,
    limitations: list[str],
    non_comparable_reasons: list[str],
) -> tuple[str, str, str, str, str, str]:
    """Return (long_csv, wide_csv, sidecar_json, report_html, report_md, export_sha256)."""
    # 1. Anonymous long-table CSV
    long_buf = io.StringIO()
    lw = csv.writer(long_buf, lineterminator="\n")
    long_cols = [
        "subject_key", "session_key", "condition_label", "window_key", "window_digest", "metric",
        "channel_or_edge", "band", "value", "unit", "status", "effective_duration_s",
        "missing_reason", "input_digest", "output_sha256",
    ]
    lw.writerow(long_cols)
    for r in rows:
        lw.writerow([_fmt_val(r.get(c)) for c in long_cols])
    long_csv = long_buf.getvalue()

    # 2. Derived wide-table CSV (never fills missing/blocked with 0)
    wide_keys = sorted({f"{r.get('metric')}__{r.get('band')}__{r.get('channel_or_edge')}" for r in rows if r.get("metric")})
    units = {key: None for key in wide_keys}
    grouped: dict[tuple[str, ...], dict[str, str]] = {}
    for r in rows:
        pk = (str(r.get("subject_key", "")), str(r.get("session_key", "")), str(r.get("condition_label", "")), str(r.get("window_key", "")), str(r.get("window_digest", "")))
        cell_key = f"{r.get('metric')}__{r.get('band')}__{r.get('channel_or_edge')}"
        if r.get("unit"):
            if units[cell_key] not in (None, r["unit"]):
                raise ValueError("同一宽表列出现单位冲突")
            units[cell_key] = r["unit"]
        if cell_key in grouped.get(pk, {}):
            raise ValueError("重复宽表单元，禁止覆盖冻结结果")
        grouped.setdefault(pk, {})[cell_key] = _fmt_val(r.get("value"))

    wide_buf = io.StringIO()
    ww = csv.writer(wide_buf, lineterminator="\n")
    ww.writerow(["subject_key", "session_key", "condition_label", "window_key", "window_digest", *wide_keys])
    for pk in sorted(grouped.keys()):
        ww.writerow([*pk, *(grouped[pk].get(k, "") for k in wide_keys)])
    wide_csv = wide_buf.getvalue()

    # 3. Asset back-reference map for JSON sidecar
    asset_refs: dict[str, dict[str, Any]] = {}
    for idx, r in enumerate(rows, start=1):
        asset_refs[f"row_{idx}"] = {
            "recording_anon_key": r.get("recording_anon_key", ""),
            "start_s": r.get("start_s"),
            "end_s": r.get("end_s"),
            "window_digest": r.get("window_digest"),
            "montage_digest": r.get("montage_digest"),
            "comparison_start_s": r.get("comparison_start_s"),
            "metric": r.get("metric"),
            "evidence": _public_evidence(r.get("evidence")),
            **{k: r.get(k) for k in ("value", "unit", "status", "band", "window_key", "condition_label",
                                      "subject_key", "session_key", "effective_duration_s")},
            "input_digest": r.get("input_digest"),
            "implementation_version": r.get("implementation_version"),
            "output_sha256": r.get("output_sha256"),
        }

    figures, figure_refs = build_figures(rows)
    sidecar = {
        "figure_back_references": figure_refs,
        "wide_column_dictionary": units,
        "schema_version": recipe_version,
        "batch_id": batch_id,
        "recipe_sha256": recipe_sha256,
        "row_count": len(rows),
        "column_dictionary": list(COLUMN_DICTIONARY),
        "methods": methods_summary,
        "limitations": limitations,
        "non_comparable_reasons": non_comparable_reasons,
        "disclaimer": "本报告仅基于已冻结的科研计算快照生成，不作医学诊断或疗效宣称。",
        "asset_back_references": asset_refs,
        "long_csv_sha256": hashlib.sha256(long_csv.encode("utf-8")).hexdigest(),
        "wide_csv_sha256": hashlib.sha256(wide_csv.encode("utf-8")).hexdigest(),
    }

    # 4. Printable Markdown & HTML single-subject scientific report
    md_lines = [
        f"# EEG 科研分析报告（批次 {batch_id}）",
        "",
        "> **声明**：本报告仅基于已冻结的科研计算快照生成，不作医学诊断或疗效宣称。",
        "",
        f"- 配方版本：`{recipe_version}` / 摘要：`{recipe_sha256[:16]}`",
        f"- 方法摘要：{methods_summary}",
        f"- 局限性：{'; '.join(limitations) if limitations else '无额外标注'}",
        f"- 不可比/阻断说明：{'; '.join(non_comparable_reasons) if non_comparable_reasons else '无'}",
        "",
        "| 行键 | 受试者 | 会话 | 条件 | 窗口 | 指标 | 频段 | 数值 | 单位 | 有效时长(s) | 状态 | 来源摘要 |",
        "|---|---|---|---|---|---|---|---:|---|---:|---|---|",
    ]
    html_rows: list[str] = []
    for index, r in enumerate(rows, 1):
        md_lines.append(
            f"| row_{index} "
            f"| {r.get('subject_key','')} | {r.get('session_key','')} | {r.get('condition_label','')} | "
            f"{r.get('window_key','')} | {r.get('metric','')} | {r.get('band','')} | "
            f"{_fmt_val(r.get('value'))} | {r.get('unit','')} | {_fmt_val(r.get('effective_duration_s'))} | "
            f"{r.get('status','')} | {str(r.get('input_digest',''))[:10]} |"
        )
        html_rows.append(
            f"<tr id='row_{index}'><td>row_{index}</td>" + "".join(
                f"<td>{html.escape(_fmt_val(r.get(k)))}</td>"
                for k in ("subject_key", "session_key", "condition_label", "window_key", "metric", "band", "value", "unit", "effective_duration_s", "status")
            ) + f"<td>{html.escape(str(r.get('input_digest',''))[:10])}</td></tr>"
        )

    report_md = "\n".join(md_lines) + "\n"
    report_html = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>EEG 科研分析报告 {html.escape(batch_id)}</title>"
        "<style>figure{break-inside:avoid;margin:18px 0}svg{width:100%}td{overflow-wrap:anywhere}tr:target{background:#e0f2fe}@media print{@page{size:landscape}}body{font-family:system-ui,sans-serif;margin:24px;color:#0f172a;}table{border-collapse:collapse;width:100%;font-size:12px;}"
        "th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;}th{background:#f1f5f9;}.warn{background:#fffbeb;padding:10px;border:1px solid #fde68a;margin-bottom:14px;}</style>"
        f"</head><body><h1>EEG 科研分析报告（{html.escape(batch_id)}）</h1>"
        "<div class='warn'>本报告仅基于已冻结的科研计算快照生成，不作医学诊断或疗效宣称。</div>"
        f"<p><strong>配方版本：</strong>{html.escape(recipe_version)} · <strong>摘要：</strong>{html.escape(recipe_sha256[:16])}</p>"
        f"<p><strong>方法：</strong>{html.escape(methods_summary)}</p>"
        f"<p>局限性：{html.escape('; '.join(limitations) or '无额外标注')}</p>"
        f"<p>不可比/阻断：{html.escape('; '.join(non_comparable_reasons) or '无')}</p>"
        f"{figures}"
        "<table><thead><tr><th>行键</th><th>受试者</th><th>会话</th><th>条件</th><th>窗口</th><th>指标</th><th>频段</th><th>数值</th><th>单位</th><th>有效时长(s)</th><th>状态</th><th>摘要</th></tr></thead>"
        f"<tbody>{''.join(html_rows)}</tbody></table></body></html>"
    )

    sidecar["report_html_sha256"] = hashlib.sha256(report_html.encode()).hexdigest()
    sidecar["report_markdown_sha256"] = hashlib.sha256(report_md.encode()).hexdigest()
    sidecar_json = json.dumps(sidecar, ensure_ascii=False, indent=2, sort_keys=True)
    for lbl, txt in (("long_csv", long_csv), ("wide_csv", wide_csv), ("sidecar_json", sidecar_json), ("report_md", report_md), ("report_html", report_html)):
        assert_no_privacy_leaks(txt, label=lbl)

    export_sha = hashlib.sha256((long_csv + wide_csv + sidecar_json).encode("utf-8")).hexdigest()
    return long_csv, wide_csv, sidecar_json, report_html, report_md, export_sha
