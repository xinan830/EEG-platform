# Analysis Review linked RBP interval

## ADDED Requirements

### Requirement: RBP linked interval is computed and pinned

When a user applies a linked absolute time interval whose duration is supported by the RBP dynamic-window policy to an open Review RBP panel, the system MUST request RBP using that interval as the actual analysis window, preserve the active analysis inputs, and show the returned actual interval as pinned. Moving or playing the main review cursor MUST NOT replace the pinned RBP result.

#### Scenario: Apply a 50–70 second link

- WHEN the user applies `[50, 70)` seconds to RBP
- THEN the RBP request uses absolute start 50 seconds, end 70 seconds, and a 20-second analysis window ending at sample time 70 seconds
- AND the request preserves the selected channel set, montage, preprocessing/reference, and notch settings
- AND the panel shows the backend-returned RBP interval and a locked indication

#### Scenario: Cursor moves while RBP is pinned

- WHEN the main review cursor moves or playback advances while RBP is pinned
- THEN no cursor-driven request replaces the pinned RBP result

#### Scenario: Unlink the RBP time field

- WHEN the user unlinks the RBP time field
- THEN the saved unlinked RBP configuration is restored
- AND RBP resumes its configured dynamic window following the current cursor

#### Scenario: Invalid or unavailable interval

- WHEN the interval is non-finite, non-positive, outside the recording, or the returned sample bounds do not represent the requested interval
- THEN the client does not claim the interval is locked to the requested range and surfaces the computation/validation failure
