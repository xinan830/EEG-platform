"""Print-safe charts from frozen scientific rows. Never re-estimate a metric here."""
from collections import defaultdict
import hashlib
from html import escape
import math


def build_figures(rows):
    groups = defaultdict(list)
    for i, row in enumerate(rows, 1):
        if row["status"] != "succeeded" or row.get("value") is None:
            continue
        if not math.isfinite(row["value"]):
            raise ValueError("非有限指标无法绘图")
        key = tuple(row[k] for k in ("subject_key", "metric", "band", "unit"))
        groups[key].append((f"row_{i}", row))

    figures, refs = [], {}
    for key, series in groups.items():
        title = escape(" · ".join(key))
        values = [row["value"] for _, row in series]
        low, high = min(0, min(values)), max(0, max(values))
        scale = 350 / (high - low or 1)
        zero = 305 - low * scale
        for start in range(0, len(series), 14):
            page = series[start:start + 14]
            fid = f"figure_{len(refs) + 1}"
            height = 34 * len(page) + 16
            parts = [
                f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 840 {height}' role='img' "
                f"aria-label='{title}' font-size='14'><title>{title}</title>",
                f"<path d='M{zero:.3f} 4V{height - 4}' stroke='#64748b'/>",
            ]
            for i, (rid, row) in enumerate(page):
                y = 34 * i + 10
                value = row["value"]
                label = f"{rid} · [{row['start_s']}, {row['end_s']}) s"
                if row["metric"].startswith("comparison_ab_"):
                    label += f" → {row['comparison_start_s']} s"
                color = "#b45309" if value < 0 else "#0369a1"
                x = zero + min(value, 0) * scale
                parts.append(
                    f"<a href='#{rid}'><text x='4' y='{y+15}'>{escape(label)}</text>"
                    f"<rect x='{x:.3f}' y='{y}' width='{abs(value)*scale:.3f}' height='20' fill='{color}'/>"
                    f"<text x='670' y='{y+15}'>{value:.8g}</text></a>")
            svg = "".join(parts) + "</svg>"
            figures.append(f"<figure id='{fid}'><figcaption>{fid} · {title}</figcaption>{svg}</figure>")
            refs[fid] = dict(row_ids=[rid for rid, _ in page], svg_sha256=hashlib.sha256(svg.encode()).hexdigest(),
                             axis_min=low, axis_max=high, unit=key[-1])
    return "".join(figures), refs
