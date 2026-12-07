# Design

## Context

The cortex and deep-structure payloads already preserve atlas IDs, and the 143 deep entries have Chinese and English metadata. Hindbrain structures currently share ID zero and are emitted as one mesh, so the viewer cannot address them individually. The existing anatomy panel already owns group toggles, hemisphere selection, transparency, and explode controls.

## Goals / Non-Goals

**Goals:** Preserve source identity for every included deep and hindbrain structure, expose one grouped search-and-select directory for 277 structures, and keep rendering in the existing Three.js viewer.

**Non-Goals:** No new anatomy source, clinical interpretation, algorithm changes, or individual MRI registration.

## Decisions

1. Reuse per-vertex structure IDs for deep and hindbrain geometry. The mesh simplifier processes each source structure independently, so each output vertex can retain its source ID. Hindbrain IDs and metadata will be added to the existing NPZ/JSON asset and viewer payload.
2. Keep one mesh per existing anatomical group. Apply per-structure visibility by filtering triangle indices from the retained group index buffers, avoiding one render object per each of 173 structures.
3. Use source GLB structure names as stable codes and provide readable names, parent group, hemisphere, and educational description in metadata. Missing educational descriptions remain explicitly unavailable.
4. Put search, seven expandable categories, selected-structure details, visibility/isolate controls, and an individual-structure explode slider in the existing anatomy panel. Keep whole-model explosion independent and reset both controls together.
5. Add the 104 named Allen cortical regions to this same directory, excluding atlas ID 0 (`unknown`). Retain the existing atlas color/pinning workflow in the atlas mode.

## Risks / Trade-offs

- [Source mesh names may not map cleanly to common Chinese names] → Keep the original English source name, use a curated mapping for known structures, and label unmapped names without inventing functional claims.
- [Filtering indices each time a checkbox changes costs CPU] → Rebuild only the affected group's index buffer and keep the number of render meshes fixed.
- [Cortical atlas boundaries can share mesh triangles] → Individual cortical selection and explosion use the atlas vertex IDs already attached to the cortex mesh; the atlas remains the authority for region membership.
- [The asset schema changes] → Regenerate the packaged asset from the configured GLB, update its model version and SHA-256, and deploy backend and desktop assets together. Rollback by reverting the asset and payload code together.

## Migration Plan

Regenerate the current Allen asset with stable structure IDs and metadata, serve the added hindbrain labels through the existing viewer payload, then deploy the backend and desktop bundle together. Existing group controls remain available during and after migration.

## Testing Strategy

Run asset/payload contract tests for ID-to-mesh alignment and group coverage, JavaScript syntax checks, focused desktop tests, and a WPF build. Validate `openspec` and diff hygiene. Do not treat these checks as anatomical or clinical validation.
