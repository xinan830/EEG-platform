# Tasks

## 1. Structure identity and payload

- [x] 1.1 Preserve unique hindbrain source structure IDs and metadata in the generated Allen asset.
- [x] 1.2 Forward hindbrain region metadata and per-vertex IDs through the existing 3D brain payload.
- [x] 1.3 Add focused assertions that deep and hindbrain IDs align with metadata and source group counts.

## 2. Hierarchical anatomy browser

- [x] 2.1 Add grouped search and expandable structure lists to the existing anatomy panel.
- [x] 2.2 Support structure selection, visibility toggles, isolate, and reset while preserving group and hemisphere controls.
- [x] 2.3 Display selected structure name, source label, hemisphere, group, and available educational description.
- [x] 2.4 Verify JavaScript syntax, focused desktop tests, WPF build, OpenSpec validation, and diff hygiene.

## 3. Complete anatomy directory and selected-structure explosion

- [x] 3.1 Combine the 104 named cortical gyri with the existing deep and hindbrain structures in one directory, grouped into seven categories with verified counts.
- [x] 3.2 Add selected-structure explosion independently from whole-model explosion and reset it consistently on selection change and reset.
- [x] 3.3 Verify all 277 entries and category counts, JavaScript syntax, focused payload tests, OpenSpec validation, and diff hygiene.
