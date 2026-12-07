# Design

## Context

`Topomap3DWebPayloadBuilder` already receives the selected `TopomapField`, whose points carry channel values and whose field carries the unit. The WebView payload currently sends only normalized colors. The Three.js scene keeps a pinned atlas region and the transformed scalp electrode positions, but its atlas side card only renders the region list.

## Goals / Non-Goals

**Goals:**
- Forward the existing finite, quality-eligible field value with each electrode while preserving normalized color behavior.
- Keep atlas selection and anatomy details independent from incoming window updates.
- Match the selected region's mesh-space vertex centroid to the nearest electrodes in the same normalized 3D scene, and refresh their values per payload.
- Render all recording-derived labels and numbers as text, and explicitly label the values as scalp-electrode projections.

**Non-Goals:**
- No new scientific calculation, backend contract, EEG filtering, interpolation, source localization, or claim of cortical activity.
- No changes to the existing region-selection interaction or atlas coloring.

## Decisions

1. **Reuse `TopomapField` and the existing scene message.** Add the raw numeric point value to the existing electrode payload next to `valueNorm`. This avoids another request and keeps unit, field, and time ownership with the current analysis result. Missing, non-finite, or excluded points remain absent.

2. **Use region mesh centroid and transformed electrode coordinates.** Average normalized cortex vertices assigned to the selected region, then sort currently rendered electrodes by squared Euclidean distance and display at most three with finite raw values. Both coordinate sets already use the same scene transform. A centroid/nearest-electrode relation is a display projection only, not a source model.

3. **Separate persistent anatomy from live field detail.** Keep the atlas region list rebuild keyed by atlas and pinned region, while refreshing the detail panel on every `setSceneState`. The pinned ID survives window updates. Clear stale electrode values when the new message has no valid field.

4. **Build detail content with DOM text nodes.** Region metadata is bundled, but electrode labels originate in recordings. Use `textContent` for panel values to avoid treating channel names as markup.

## Risks / Trade-offs

- [A region centroid can be spatially distant from scalp electrodes] → Show only the three nearest electrodes, retain their labels and values, and describe them as scalp projections rather than region measurements.
- [A field may contain no valid point for the active montage] → Keep anatomy visible and show an explicit unavailable state instead of reusing prior-window values.
- [The payload carries one extra numeric value per rendered electrode] → Values are already present in the local `TopomapField`; the additional JSON size is small and does not alter backend/API transport.

## Migration Plan

No persisted data or API migration is required. Deploy the desktop bundle and WebView assets together. Rollback by reverting the scene payload and atlas panel changes; existing consumers ignore the added per-electrode property.

## Testing Strategy

Add a focused C# payload-builder test that verifies a valid original value and unit survive while normalized display color remains present, and excluded values are omitted. Run the targeted desktop test and a WPF build, then validate the OpenSpec change and diff hygiene.
