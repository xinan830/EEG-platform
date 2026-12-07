# Tasks

## 1. Scene field-value contract

- [x] 1.1 Add a payload-builder regression test for valid raw field values, declared units, and quality-excluded points, and verify the focused test fails before the payload change.
- [x] 1.2 Forward finite quality-eligible raw field values beside normalized colors and preserve them through electrode layout updates; verify the focused payload test passes.

## 2. Persistent atlas review details

- [x] 2.1 Add a selected-region detail area and refresh it from the pinned atlas region and current scene field, showing up to three nearest valid electrode values with unit and window while using text-only DOM rendering; verify the scene scripts parse and the WPF build succeeds.
- [x] 2.2 Validate the OpenSpec change and run targeted desktop tests plus diff hygiene; verify `openspec validate --strict`, the selected test, and `git diff --check` pass.
