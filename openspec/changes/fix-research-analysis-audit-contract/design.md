## Context

The real catalog uses AuditService; no-op callbacks in tests accepted an invalid
call signature. Entropy/PAC computed real results, then failed at audit recording.
The replay uses an isolated catalog, unchanged original samples, absolute recording
seconds, float64 V internally, and explicit REF/AVG test snapshots.

## Goals / Non-Goals

Restore the existing HTTP success/audit contract and validate it against SQLite.
No solver, dependency or public schema redesign. Existing CAP/HMM manual and
frozen gates remain open; source localization remains disabled. The real-data
replay exposed a preprocessing defect, so this change now includes a narrowly
scoped correction to the strict bad-segment path and its detection identity.

## Decisions

Use the existing AuditService signature directly. Never catch or hide audit
failures, disable auditing, or retry scientific calculations to mask this defect.
Use real AuditService in existing small API fixtures and assert request correlation,
recording identity, algorithm version and scientific parameters in persisted events.
Real-recording output stays in ignored .artifacts; no patient content enters Git.

For strict `contiguous_clean_segments` preparation, derive the amplitude-PTP
candidate from the finite-run 0.5–45 Hz inspection signal (limited by Nyquist),
then apply the resulting mask to the original broadband source before final
analysis filtering. Keep MNE muscle-zscore detection on the unfiltered broadband
source so EMG energy is retained. Reuse the shared inspection primitive and keep
manual rejection ahead of both automatic detectors. Advance the artifact
detection version so cached QC, prepared signals and reviewed ICA cannot survive
the changed detection semantics.

## Risks / Trade-offs

The test harness records ICA decisions only in its disposable test catalog and
identifies them as simulated, never as human confirmation or scientific accuracy
certification. REF ICLabel rejection/fallback is expected and must remain visible.
Full-recording replay does not substitute for independent signal ground truth,
interactive WPF checks or actual frozen-package delivery verification.

Dynamic clustering seed stability is a reported diagnostic, not a pass/fail
claim about physiological state truth. After the strict-path correction, rerun
the original recording and only call formerly unavailable analyses computed if
they pass the existing coverage/quality gates. The 3D source solver remains out
of scope and disabled.

## Validation

Run the two affected HTTP tests, replay failed real-data scenarios after correction,
validate strict OpenSpec and file-size/diff gates. Preserve initial failure evidence.
