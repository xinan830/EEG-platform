"""Reuse canonical annotated Welch measurements within one immutable prepared source."""

from collections import OrderedDict
from concurrent.futures import Future, TimeoutError
from copy import deepcopy
from dataclasses import replace
from threading import Lock

from app.scientific.primitives import (
    DEFAULT_SPECTRAL_GATEWAY, SpectralEstimate, WelchSegmentCache, call_spectrum_estimator, uses_default_annotated_gateway,
)
from app.services.preprocessing.analysis_preprocess_cache import AnalysisPreprocessCache


class PreparedSpectra:
    """One source owns a small LRU. Only completed spectra count against its budget."""

    def __init__(self):
        self._lock = Lock()
        self._entries = OrderedDict()
        self._pending = {}
        self._bytes = 0

    def estimate(self, key, compute, check):
        if check:
            check()
        with self._lock:
            hit = self._entries.get(key)
            if hit is not None:
                self._entries.move_to_end(key)
            pending = self._pending.get(key)
            owner = hit is None and pending is None
            if owner:
                pending = self._pending[key] = Future()
        if hit is not None:
            result = hit[0]
        elif owner:
            # Only the pure estimator is shared; no request cancellation token enters it.
            try:
                result = compute()
                result.freqs.flags.writeable = False
                result.psd.flags.writeable = False
                size = result.freqs.nbytes + result.psd.nbytes
                with self._lock:
                    if size <= 4 * 1024 * 1024:
                        self._entries[key] = result, size
                        self._bytes += size
                        while len(self._entries) > 16 or self._bytes > 4 * 1024 * 1024:
                            _, (_, removed) = self._entries.popitem(last=False)
                            self._bytes -= removed
                pending.set_result(result)
            except BaseException as exc:
                pending.set_exception(exc)
                raise
            finally:
                with self._lock:
                    self._pending.pop(key, None)
        else:
            while True:
                if check:
                    check()
                try:
                    result = pending.result(timeout=0.05)
                    break
                except TimeoutError:
                    if pending.done():
                        result = pending.result()
                        break
        if check:
            check()
        # Response builders attach metadata; never give them another request's mutable evidence.
        return replace(result, evidence=deepcopy(result.evidence))


def shared_spectrum(gateway, window, rate, *, preprocessing, mask_key=None, check=None, **options) -> SpectralEstimate:
    def compute():
        return call_spectrum_estimator(gateway, window, rate, **options)

    prepared = getattr(preprocessing, "prepared_cache", None)
    if (not isinstance(prepared, AnalysisPreprocessCache)
            or options["quality_policy"] != "per_channel_annotation"
            or options.get("include_welch_segments")
            or (options.get("segment_cache") is not None and type(options["segment_cache"]) is not WelchSegmentCache)
            or gateway is not DEFAULT_SPECTRAL_GATEWAY or not uses_default_annotated_gateway(gateway)):
        return compute()
    cache = prepared.derived_cache(options["source_array"], PreparedSpectra)
    if cache is None:
        return compute()
    key = (options["window_start_sample"], len(window), tuple(options["channel_names"]),
           rate, options["low_hz"], options["high_hz"], mask_key)
    return cache.estimate(key, compute, check)
