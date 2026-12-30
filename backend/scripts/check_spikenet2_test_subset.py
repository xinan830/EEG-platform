"""Small subject-disjoint replay of official SpikeNet2 event and control Test inputs."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import h5py
import numpy as np
import onnxruntime as ort
from scipy.io import loadmat

from app.scientific.primitives.spikenet2_events import SpikeNet2ScoredWindow, generate_spikenet2_candidates
from app.scientific.primitives.spikenet2_input import SPIKENET2_MONO_19_CHANNELS, preprocess_spikenet2_window


def read_rows(path, delimiter):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def evaluate(data, labels, model):
    events = read_rows(labels / "lut_labelled_20230628.csv", ";")
    controls = read_rows(labels / "controlset.csv", ",")
    outside = {r[field].split("_")[0] for table, field in ((events, "eeg_file"), (controls, "EEG_index"))
               for r in table if r["Mode"] != "Test"}
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    assert digest == json.loads(model.with_name("manifest.json").read_text())["onnx_sha256"]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])

    def score(window):
        prepared = preprocess_spikenet2_window(window)
        if not prepared.is_valid:
            return None, prepared
        batch = prepared.tensor_f32[None]
        value = session.run(None, {session.get_inputs()[0].name: batch})[0].item()
        assert 0 <= value <= 1
        return value, prepared

    def select(group, count):
        names = sorted((data / f"{group}_test.txt").read_text().splitlines())
        selected = [n for n in names if n.split("_")[0] not in outside][:count]
        assert len(set(selected)) == count
        return selected

    summary = {"model_sha256": digest}
    for group in ("pos", "neg"):
        scores = []
        for name in select(group, 5):
            path = data / "Events" / f"real_{group}_test" / name
            label, = [row for row in events if row["event_file"] == path.stem]
            assert label["Mode"] == "Test" and (float(label["fraction_of_yes"]) > .5) == (group == "pos")
            sample = loadmat(path, simplify_cells=True)
            assert sample["Fs"] == 128 and tuple(sample["channels"]) == (*SPIKENET2_MONO_19_CHANNELS, "EKG")
            scores.append(score(sample["data"][:19, 32:160])[0])
        summary[group] = scores

    name, = select("ctrl", 1)
    control, = [r for r in controls if r["EEG_index"] == Path(name).stem]
    assert control["Mode"] == "Test" and control["Spikes"] == "0"
    with h5py.File(data / "EEG" / "hm_negative_eeg_test" / name) as source:
        channels = tuple("".join(map(chr, source[ref][()].flatten())) for ref in source["channels"][0])
        assert channels == (*SPIKENET2_MONO_19_CHANNELS, "EKG") and source["Fs"][0, 0] == 128
        values = source["data"][:60 * 128, :19].T
    windows = []
    for start in range(0, values.shape[1] - 127, 32):
        value, prep = score(values[:, start:start + 128])
        windows.append(SpikeNet2ScoredWindow(start // 32, start / 128, start / 128 + 1, start,
                       start + 128, value, prep.is_valid, prep.invalid_reason, len(prep.suppressed_channel_indices)))
    candidates, seconds, _, _ = generate_spikenet2_candidates(windows, generation_threshold=.5, merge_gap_s=.5)
    summary["control"] = dict(windows=len(windows), valid_seconds=seconds, candidates=len(candidates),
                              exclusions=dict(Counter(w.invalid_reason for w in windows if not w.is_valid)))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "labels", "model"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.data, args.labels, args.model), indent=2))
