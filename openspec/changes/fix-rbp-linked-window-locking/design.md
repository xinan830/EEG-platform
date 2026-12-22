# Design: exact linked RBP interval

The Review client will reuse RBP's existing on-demand dynamic endpoint. For a requested `[start_s, end_s)` interval supported by the declared RBP window policy, it sends an RBP dynamic configuration whose analysis range is that interval, whose dynamic window equals the interval duration, whose existing valid refresh step is retained, and whose cursor sample maps to `end_s`. The backend's existing window planner then computes the exact requested window. Existing preprocessing and montage fields are copied from the active immutable request snapshot.

The RBP panel state owns only the user-visible lock and range label. The open Review slot retains the original on-demand request while a link lock is active. Cursor fan-out short-circuits for locked RBP. Unlinking the time field reattaches the saved original request and loads at the current review cursor. Repeated link applications retain the first unlocked request as the restoration point.

The lock is valid only for a finite positive interval inside the recording. Backend-returned start/end sample bounds are authoritative; if they do not match the requested interval within the sample-boundary tolerance, the client must not label the result as locked to the requested interval.

Alternatives rejected: changing only the label or moving the cursor keeps the scientific request at 10 seconds; mutating the global RBP defaults would affect unrelated panels and later requests; adding a separate static API is unnecessary because the current on-demand RBP path already computes a single arbitrary-duration window and supplies its topomap identity.

Validation covers request configuration and cursor endpoint, lock presentation, cursor fan-out suppression, unlink restoration, and targeted Release build/tests. No backend API or formula changes are expected.
