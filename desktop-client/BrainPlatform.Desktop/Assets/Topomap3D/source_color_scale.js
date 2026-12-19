import { evalColormap } from "./colormaps.js";

function evalInferno01(value) {
  const t = Math.max(0, Math.min(1, value));
  if (t < 0.5) {
    const f = t * 2;
    return [(140 + 97 * f) / 255, (36 + 69 * f) / 255, (108 - 71 * f) / 255];
  }
  const f = (t - 0.5) * 2;
  return [(237 + 15 * f) / 255, (105 + 139 * f) / 255, (37 + 127 * f) / 255];
}

export function evalSourceColor01(norm, ao, cmap) {
  let r = (188 / 255) * ao, g = (198 / 255) * ao, b = (212 / 255) * ao;
  if (norm > 0.16) {
    const t = Math.max(0, Math.min(1, (norm - 0.16) / 0.84));
    const blend = Math.pow(t, 0.65);
    const [hr, hg, hb] = cmap === "inferno" ? evalInferno01(0.35 + 0.65 * t) : evalColormap(0.18 + 0.82 * t, cmap);
    const shade = 0.92 + 0.08 * ao;
    r = r * (1 - blend) + hr * shade * blend;
    g = g * (1 - blend) + hg * shade * blend;
    b = b * (1 - blend) + hb * shade * blend;
  }
  return [r, g, b];
}

export function evalDivergingColor(signedNorm, ao = 1.0) {
  const s = Math.max(-1, Math.min(1, Number.isFinite(signedNorm) ? signedNorm : 0));
  const neutral = 212 / 255;
  const shade = (0.90 + 0.10 * ao) * ao;
  if (Math.abs(s) < 1e-6) return [neutral * ao, neutral * ao, neutral * ao];
  const t = Math.pow(Math.abs(s), 0.72);
  if (s > 0) {
    // 0 -> neutral gray-white, +1 -> deep red (#dc2626)
    const r = neutral + (220 / 255 - neutral) * t;
    const g = neutral + (38 / 255 - neutral) * t;
    const b = neutral + (38 / 255 - neutral) * t;
    return [r * shade, g * shade, b * shade];
  }
  // 0 -> neutral gray-white, -1 -> deep blue (#2563eb)
  const r = neutral + (37 / 255 - neutral) * t;
  const g = neutral + (99 / 255 - neutral) * t;
  const b = neutral + (235 / 255 - neutral) * t;
  return [r * shade, g * shade, b * shade];
}

export function evalSourceVertexColor(val, maxScore, ao, cmap, isDiverging) {
  if (isDiverging) return evalDivergingColor(val / Math.max(1e-6, maxScore), ao);
  const norm = Math.max(0, Math.min(1, val / Math.max(1e-6, maxScore)));
  return evalSourceColor01(norm, ao, cmap);
}
