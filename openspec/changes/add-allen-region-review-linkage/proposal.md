# Proposal

## Why

The 3D Allen atlas can pin a region, but the review view does not keep its anatomy and current field context visible. The scene already receives a topomap field for the active analysis window, so the atlas can present nearby electrode measurements without introducing another algorithm or data request.

## What Changes

- Keep the selected atlas region's name and available anatomy metadata visible in the atlas panel.
- Show up to three nearest electrodes with valid values from the current topomap field, including the field unit and current window.
- Refresh values whenever the review scene receives a new field window while preserving the pinned region.
- Label the values as scalp-electrode projections and do not imply cortical source activity.

## Capabilities

### New Capabilities
- `desktop/allen-region-field-linkage`: persistent selected Allen region details and current-window nearby electrode field values in the 3D review atlas.

### Modified Capabilities

## Impact

- WPF 3D topomap scene payload builder and its focused contract tests.
- Bundled Three.js atlas interaction and review panel presentation.
- No backend API, signal-processing, scientific algorithm, time, channel-order, or unit contract changes. Existing `TopomapField` values and unit are forwarded to the WebView for display.
- No data migration or dependency changes.
