# Design

Serve the Allen asset with its native Allen and lobar labels through the current cortex response. The desktop atlas selector defaults to Allen's 104 cortical gyral regions and offers the Allen-derived lobes. DK and Yeo-7 are not exposed by this view. Allen anatomy controls remain tied to the Allen surface.

Keep the Allen display fit and record its actual affine and source hashes. Name the validation metric as distance to the supporting planes of the cropped GNM scalp convex hull. It does not measure distance to the actual scalp surface or validate anatomical registration.

The API rejects a missing, malformed, or mismatched packaged mesh with the existing structured cortex asset error. A rollback can restore the previously shipped fsaverage-only implementation and its packaged pair together.
