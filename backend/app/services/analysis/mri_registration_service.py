"""Application service coordinating local T1 MRI display registration."""

from __future__ import annotations

from concurrent.futures import Future, wait
from dataclasses import dataclass, field
from contextlib import nullcontext
import hashlib
from threading import Lock
from typing import Any, Callable

from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.models.mri_registration import MappingResult, Registration
from app.scientific.primitives import MRI_TEMPLATE_SHA256, fit_display
from app.services.analysis.mri_registration_store import MriRegistrationStore


class MriTemplateChangedError(ValueError):
    code = "MRI_TEMPLATE_CHANGED"


class MriRegistrationRejectedError(ValueError):
    code = "MRI_REGISTRATION_REJECTED"


@dataclass
class _Flight:
    result: Future[MappingResult] = field(default_factory=Future)
    consumers: set[ResearchAnalysisExecutionControl] = field(default_factory=set)


class MriRegistrationService:
    """Coalesce identical registration keys without holding a global lock during fitting."""

    VERSION = "t1-ras-ncc-v1"

    def __init__(
        self,
        store: MriRegistrationStore,
        *,
        fit_fn: Callable[[Any, Any], tuple[Any, float, float]] = fit_display,
        template_sha256: str = MRI_TEMPLATE_SHA256,
        compute_coordinator: Any = None,
    ) -> None:
        self._store = store
        self._fit_fn = fit_fn
        self._template_sha256 = template_sha256
        self._coordinator = compute_coordinator
        self._lock = Lock()
        self._inflight: dict[str, _Flight] = {}

    def register(self, payload: Registration, *,
                 control: ResearchAnalysisExecutionControl | None = None) -> MappingResult:
        control = control or ResearchAnalysisExecutionControl()
        control.check_cancelled()
        if payload.template_sha256 != self._template_sha256:
            raise MriTemplateChangedError("标准影像版本不匹配")
        key = hashlib.sha256((self.VERSION + payload.model_dump_json()).encode()).hexdigest()
        with self._lock:
            flight = self._inflight.get(key)
            owner = flight is None
            if flight is None:
                flight = self._inflight[key] = _Flight()
            flight.consumers.add(control)

        try:
            if owner:
                try:
                    result = self._resolve(key, payload, flight)
                except BaseException as exc:
                    flight.result.set_exception(exc)
                else:
                    flight.result.set_result(result)
            while not flight.result.done():
                control.check_cancelled()
                wait([flight.result], timeout=.05)
            control.check_cancelled()
            return flight.result.result()
        finally:
            with self._lock:
                flight.consumers.discard(control)
                if owner and self._inflight.get(key) is flight:
                    del self._inflight[key]

    def _resolve(self, key: str, payload: Registration, flight: _Flight) -> MappingResult:
        def while_owned(action=lambda: None):
            with self._lock:
                for consumer in flight.consumers:
                    try:
                        return consumer.publish_if_active(action)
                    except ResearchAnalysisCancelled:
                        continue
                if self._inflight.get(key) is flight:
                    del self._inflight[key]
            raise ResearchAnalysisCancelled("MRI_REGISTRATION_CANCELLED")

        while_owned()
        cached = self._store.read(key, expected_digest=payload.digest, expected_version=self.VERSION)
        if cached is not None:
            return cached
        lease = (self._coordinator.acquire("interactive", while_owned)
                 if self._coordinator is not None else nullcontext())
        with lease:
            while_owned()
            try:
                if self._fit_fn is fit_display:
                    affine, score, coverage = fit_display(payload.template, payload.native, check_cancelled=while_owned)
                else:
                    affine, score, coverage = self._fit_fn(payload.template, payload.native)
                result = MappingResult(
                    digest=payload.digest, version=self.VERSION, affine=affine, score=score, coverage=coverage,
                )
            except ValueError as exc:
                raise MriRegistrationRejectedError(str(exc)) from exc
        while_owned()
        self._store.write(key, result, publish=while_owned)
        return result
