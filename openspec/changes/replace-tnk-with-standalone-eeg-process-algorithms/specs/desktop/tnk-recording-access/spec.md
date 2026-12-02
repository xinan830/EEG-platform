# Spec Delta: desktop/tnk-recording-access

## REMOVED Requirements

### Requirement: TNK validates the shared source before registration
**Reason**: The TNK workbench and `tnk_biofeedback` group are completely removed from the desktop and backend.
**Migration**: Standalone official algorithms validate recordings through the standard official recording-registration and Review/Algorithm workspace pipelines.

### Requirement: Scientific execution stays in the backend
**Reason**: TNK-specific dynamic window backend access is retired together with the TNK workbench; general backend-owned scientific execution for standalone official algorithms continues to be governed by `desktop/wpf-official-algorithms` and `analysis/scientific-backend-boundaries`.
**Migration**: All standalone `eeg-process-main` algorithms execute exclusively in the Python backend and never perform DSP in C#.
