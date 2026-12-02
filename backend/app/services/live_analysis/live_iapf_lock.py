"""Acquisition/configuration-owned dependency lock, independent of card subscription order."""

from threading import RLock
from weakref import WeakKeyDictionary

from app.scientific.individualized_state import LiveIapfLockState
from .live_scalar_algorithms import LiveScalarAlgorithm


class LiveIapfLockOwner:
    def __init__(self, preprocessor):
        self._estimator = LiveScalarAlgorithm("iapf", preprocessor=preprocessor)
        self._sources = WeakKeyDictionary()
        self._lock = RLock()

    def through(self, source, *, origin_sample, endpoint, notch_hz):
        """Commit dependency windows before returning the snapshot valid at this endpoint."""
        key = (source.montage_revision, source.sampling_rate_hz, notch_hz, origin_sample)
        with self._lock:
            states = self._sources.setdefault(source, {})
            for previous in list(states):
                if previous[0] != key[0]:
                    del states[previous]
            if key not in states:
                if len(states) >= 32:
                    del states[next(iter(states))]
                states[key] = LiveIapfLockState()
            state = states[key]
            sfreq = source.sampling_rate_hz
            candidate = origin_sample + round(30 * sfreq) if state.last_attempt_sample is None else state.last_attempt_sample + round(5 * sfreq)
            config, plan = self._estimator.configure(source, {"channels": [source.channel_names[0]],
                                                              "window_s": 30., "step_s": 5., "notch_hz": notch_hz})
            while candidate <= endpoint and state.global_hz is None:
                block = source.read_samples(candidate - round(30 * sfreq), candidate, plan.channels)
                result = self._estimator.calculate(source.identity.acquisition_session_id, block, config, origin_sample)
                state.observe(candidate, result.value if result.state == "ready" and result.quality == "clean" else None,
                              origin_sample=origin_sample, sfreq_hz=sfreq)
                candidate += round(5 * sfreq)
            snapshot = state.model_copy(deep=True)
            if snapshot.locked_at_sample is not None and snapshot.locked_at_sample > endpoint:
                pairs = [(sample, value) for sample, value in zip(snapshot.candidate_endpoints, snapshot.candidates)
                         if sample <= endpoint]
                snapshot = LiveIapfLockState(candidates=[value for _, value in pairs],
                    candidate_endpoints=[sample for sample, _ in pairs],
                    last_attempt_sample=min(state.last_attempt_sample, endpoint) if state.last_attempt_sample is not None else None)
            return snapshot
