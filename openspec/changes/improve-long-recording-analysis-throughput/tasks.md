# Tasks

## 1. Measure the current pipeline

- [x] 1.1 Add separate elapsed-time metrics for compute, coverage validation, full-window publication, artifact/index writing, and verification; verify logs expose each duration and preserve total Run time.
- [x] 1.2 Add a reproducible cold-run benchmark command or documented invocation for a 7-hour RBP recording; verify it reports window count and all stage timings without clearing user data.

## 2. Store dynamic result windows in bounded chunks

- [x] 2.1 Write a versioned chunk index and grouped window NPZ files (maximum 512 windows per chunk); verify each chunk is atomically published and digest-protected.
- [x] 2.2 Read one window and bounded pages across chunk boundaries while retaining legacy v1 reads; verify order, evidence, units, and sample/time coordinates.
- [x] 2.3 Avoid eager per-window on-demand artifact duplication for runs larger than one chunk; verify completed Run previews still load from canonical chunk artifacts and small-run behavior remains supported.
- [x] 2.4 Add regression coverage with more than 25,000 synthetic windows, corrupted chunks, and legacy artifacts; verify the former 4 MiB limit no longer blocks valid pages.

## 3. Use bounded concurrency for independent windows

- [x] 3.1 Add one shared runtime execution policy for window independence and mark only verified stateless modules (including RBP, PSD, STFT, and IAPF); verify stateful replay modules remain sequential without per-algorithm concurrency implementations.
- [x] 3.2 Add one shared bounded ordered window executor used by eligible adapters, including cancellation, progress, and interactive fairness; verify no output reordering or incomplete completion.
- [x] 3.3 Compare parallel outputs against serial reference outputs for representative window-independent algorithms; verify declared numeric tolerances and provenance remain unchanged.
- [x] 3.4 Run a cold 7-hour RBP benchmark and report compute, publication, storage, and verification timings and CPU utilization; verify comparison uses identical input/configuration and bypasses result cache.

## 4. Integration verification

- [x] 4.1 Run focused backend artifact, run-queue, algorithm, and API page tests; verify all pass.
- [x] 4.2 Run `openspec validate improve-long-recording-analysis-throughput --strict`, `python backend/scripts/check_file_sizes.py`, and `git diff --check`; verify all pass.

## 5. Close concurrency and evidence-storage hot paths

- [x] 5.1 Make run-scoped Welch cache initialization and LRU operations thread-safe; verify concurrent get/put/eviction and serial-versus-parallel numerical parity.
- [x] 5.2 Encode per-window evidence as compact UTF-8 bytes (`ZIP_DEFLATED`, level 1) with `rbp-compact-spectrum-v2` (`__window_evidence_psd`) deduplication, retain compressed `window_evidence_json` in canonical `.npz` for `prepare_window_index` rebuildability, and preserve decoded evidence in full and paged previews for both legacy and new artifacts.
- [x] 5.3 Reduce ordered-executor synchronization batches and release each compute lease once; verify cancellation, fairness, completion counts, and output order.
- [x] 5.4 Re-run the same uncached 7-hour single-channel RBP benchmark and report stage timings, CPU use, and artifact size before/after.
- [x] 5.5 Re-run focused tests, OpenSpec strict validation, file-size checks, and diff hygiene.

## 6. Shared Batch Chunked Spectral Engine & Rebuildable Storage (Phase 1)

- [x] 6.1 Upgrade `welch_segments_psd` to `scipy.signal.welch` under `scipy_fft.set_workers(default_scientific_workers())` and parallelize multi-channel `preprocess_offline` via bounded worker count; verify exact parity with serial filtering and `scipy.signal.welch`.
- [x] 6.2 Add shared `batch_welch.py`, `batch_spectral.py`, and `batch_spectral_source.py` chunked spectral engine (deduplicated Welch segments per 512-window chunk, single continuous prep/provenance lookup, bounded per-chunk compute lease) and wire `RbpAlgorithm.execute_dynamic` (with `five_band_shares_batch`) to it.
- [x] 6.3 Compress canonical and chunked `window_evidence_json` with level-1 deflate and parallelize chunk `.npz` writes.
- [x] 6.4 Re-run regression suite (including all previously broken canonical `window_evidence_json` tests), `test_batch_spectral_engine.py`, `check_file_sizes.py`, `openspec validate --strict`, and cold 7-hour 1-channel + 13-channel RBP benchmarks (188 tests passed; 1-channel `C4-A1`: `18.169s` wall, `12.805s` execute+serialize, `4.527s` artifact/index, `1.438` avg CPU cores, `141.14 MB`; 13-channel all: `49.502s` wall, `37.477s` execute+serialize, `11.010s` artifact/index, `1.236` avg CPU cores, `360.74 MB`).

## 7. Multi-Algorithm Batch Rollout (Phase 2)

- [x] 7.1 Add fast structural evidence normalization in `executor.py` / `run_result_serialization.py`, create `psd/batch_runner.py`, and wire `PsdAlgorithm.execute_dynamic` to `iter_batch_annotated_spectra` with lease-safe cached-window probing.
- [x] 7.2 Add shared strict-policy batch engine (`batch_strict_spectral.py`, `batch_strict_spectral_source.py`) with posterior ROI / virtual Oz support and wire `BandRatio`, `PeakFrequency`, `ThetaBeta` (`standard` & `individualized`), `IAPF`, and `Brainbeat` (`classic` & `individualized`).
- [x] 7.3 Vectorize `estimate_spectrogram_with_quality` (`spectral.py`) and STFT band integration (`spectrogram_source.py`), and construct `StftAlgorithm` dynamic windows via `model_construct`.
- [x] 7.4 Verify full serial-vs-batch parity (`test_phase2_batch_algorithms.py`), 20-file regression suite (169 passed), `check_file_sizes.py`, `openspec validate --strict`, and 7-hour cold EDF benchmarks (PSD `C4-A1`: `35.966s` wall, `32.697s` execute+serialize, `2.896s` artifact/index, `219.32 MB`; BandRatio `C4-A1`: `23.515s` wall, `6.535s` execute+serialize, `0.071s` artifact/index, `0.90 MB`).

## 8. Persistence, Overlapped Writes & Completed-Run Chunk Fallback (Phase 3)

- [x] 8.1 Accelerate `RunRepository._json` with `pydantic_core.to_json` (preserving `NaN`/`Infinity` rejection), remove redundant read-back in `update_status`, and record `stage_timings_ms["status_persist"]` in `run_queue.py`.
- [x] 8.2 Throttle `OfflineWindowReuse` cold cache-miss refreshes to eliminate 28k+ redundant SQLite queries, and overlap canonical `.npz` write with parallel chunk/axes sidecar writes via `artifact_writers.py`.
- [x] 8.3 Add `completed_run_window_fallback.py` and wire `DynamicWindowService` so on-demand requests for large completed Runs (> 512 windows) serve directly from verified full-Run chunks with automatic fallback on corruption/mismatch.
- [x] 8.4 Verify 18-file Phase 3 regression suite (188 passed), `check_file_sizes.py`, `openspec validate --strict`, and 7-hour cold EDF benchmarks (RBP `C4-A1`: `15.100s` wall, `10.666s` execute+serialize, `3.817s` artifact/index, `0.221s` status_persist, `141.23 MB`; PSD `C4-A1`: `12.621s` wall, `8.676s` execute+serialize, `3.568s` artifact/index, `0.065s` status_persist, `219.29 MB`; BandRatio `C4-A1`: `19.108s` wall, `8.906s` execute+serialize, `0.059s` artifact/index, `9.866s` status_persist, `0.90 MB`).

## 9. Full-Run Structured Paging & Batched Dynamic STFT
- [x] 9.1 Add selective NPZ member reading, completed-run stamp cache, vectorized `_json_values`, `evidence_mode` (`full`/`compact`/`none`), `array_keys` filtering, `4096` window cap, and `pydantic_core.to_json` response path (`artifacts.py`, `artifact_writers.py`, `results.py`, `structured_pages.py`, `api/results.py`).
- [x] 9.2 Update desktop full-run paging (`500_000` max cells, RBP `compact`, STFT `none`+`power_db`, `RbpResultPreview.FromStructured` O(windows) evidence parsing).
- [x] 9.3 Implement multi-core batched bounded-context dynamic STFT (`batch_stft_source.py`, `batch_stft_evidence.py`, `stft/runner.py`) with single-open session and full parity with `execute_stft_frame`.
- [x] 9.4 Verify 10-file backend STFT/paging/Phase 2-3 suite (105 passed), desktop tests (`ReviewFullRun|Rbp|Stft`: 160 passed), `check_file_sizes.py`, `openspec validate --strict`, and 7-hour benchmarks (6-ch RBP full-run page load: `7` pages / `43.43 MB` / `4.194s`; 7-hour dynamic STFT `C4-A1` 28,227 windows: `10.458s` compute+write, `348.02 MB`, `23` pages / `270.69 MB` / `36.839s` page load).

## 10. Post-Audit Hardening & Parity Close-Out

- [x] 10.1 Restore exact `np.mean` Welch parity in `batch_strict_spectral.py`, match `(psd * 1e12) * 1e-12` scaling parity in `batch_strict_spectral_source.py`, and include `denominator_uv2`/`alpha_relative_excess` in `result_boundary_support.py` numeric tolerances.
- [x] 10.2 Extract quality-only `_evaluate_segment_quality_batch` to eliminate double FFT in `estimate_spectrogram_with_quality` and `batch_stft_source.py`, fix short-window `"Unavailable"` casing, and retain `WeakValueDictionary` per-window admission locks in `on_demand_dynamic.py`.
- [x] 10.3 Reconcile OpenSpec `design.md` and `tasks.md`, re-run the 16-file backend regression/architecture/baseline suite (`225 passed, 0 failed`), policy checks, and 7-hour cold EDF re-benchmarks (RBP `C4-A1` 28,227 windows: `18.272s` wall, `16.716s` execute+serialize, `0.963s` artifact/index, `0.123s` status_persist, `107.12 MB`, `1.368` avg CPU cores; dynamic STFT `C4-A1` 28,227 windows: `11.548s` wall, `9.002s` execute+serialize, `1.105s` artifact/index, `0.844s` status_persist, `347.99 MB`, `1.51` avg CPU cores).
