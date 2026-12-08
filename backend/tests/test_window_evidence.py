import json
from types import SimpleNamespace

import numpy as np

from app.services.analysis.window_evidence import decode_window_evidence, encode_window_evidence


def test_window_evidence_is_stored_per_window_and_reads_legacy_artifacts():
    evidence = [{"index": index, "detail": "x" * 8192} for index in range(1024)]

    encoded = encode_window_evidence([SimpleNamespace(evidence=item) for item in evidence])

    assert encoded.shape == (len(evidence),)
    assert sum(len(item) for item in encoded) > 2**20
    assert decode_window_evidence(encoded) == evidence
    assert decode_window_evidence(np.asarray(json.dumps(evidence))) == evidence
