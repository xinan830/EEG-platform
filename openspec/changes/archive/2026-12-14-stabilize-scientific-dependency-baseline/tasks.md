# Tasks

## 1. Dependency inventory and stable candidates

- [x] 1.1 Record current direct/transitive versions, release status, Python constraints, Windows x64 wheels and packaged-model compatibility; verify candidates through the configured package index and resolver.
- [x] 1.2 Refresh the NumPy/scikit-learn dependency group in `uv.lock`, retaining Python 3.10–3.12 markers; verify `uv lock --check` and inspect the lock diff.

## 2. Runtime compatibility and scientific evidence

- [x] 2.1 Install the locked environment under Python 3.12.0 and verify scientific imports plus YASA packaged classifier inference; record model warning/compatibility outcome.
- [x] 2.2 Run one targeted YASA end-to-end inference against the packaged classifier; retain existing baselines and avoid broad full-suite runs.
- [x] 2.3 Verify Windows packaging prerequisites and document any dependency that must remain prerelease or pinned due model compatibility.

## 3. Closeout

- [x] 3.1 Rebuild the Windows frozen backend with the refreshed lock and verify required scientific/model assets are present; record packaging evidence in `validation.md`.
- [x] 3.2 Run strict OpenSpec validation, lock consistency and diff whitespace checks; record versions and inference evidence in `validation.md`.
