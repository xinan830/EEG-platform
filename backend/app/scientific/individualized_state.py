"""Finite, JSON-only state for individualized metrics; independent IAPF stays unchanged."""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScientificState(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class LiveIapfLockState(ScientificState):
    """Accept ascending 30s candidates on a 5s sample grid, then freeze their median."""

    candidates: list[float] = Field(default_factory=list, max_length=3)
    candidate_endpoints: list[int] = Field(default_factory=list, max_length=3)
    last_attempt_sample: int | None = Field(default=None, ge=0)
    global_hz: float | None = Field(default=None, ge=7, le=13)
    locked_at_sample: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def valid_history(self):
        endpoints = self.candidate_endpoints
        if (len(self.candidates) != len(endpoints) or any(not 7 <= value <= 13 for value in self.candidates)
                or any(value < 0 for value in endpoints)
                or any(right <= left for left, right in zip(endpoints, endpoints[1:]))):
            raise ValueError("IAPF_LOCK_STATE_INVALID: candidate history")
        if endpoints and (self.last_attempt_sample is None or endpoints[-1] > self.last_attempt_sample):
            raise ValueError("IAPF_LOCK_STATE_INVALID: attempted endpoint")
        if len(self.candidates) == 3:
            if self.global_hz != float(np.median(self.candidates)) or self.locked_at_sample != endpoints[-1]:
                raise ValueError("IAPF_LOCK_STATE_INVALID: median or lock boundary")
        elif self.global_hz is not None or self.locked_at_sample is not None:
            raise ValueError("IAPF_LOCK_STATE_INVALID: premature lock")
        return self

    def observe(self, endpoint: int, candidate_hz: float | None, *, origin_sample: int, sfreq_hz: float) -> bool:
        """Return true only for the first lock; duplicate/bad windows do not clear candidates."""
        window, step = round(30 * sfreq_hz), round(5 * sfreq_hz)
        if step <= 0 or endpoint < origin_sample + window or (endpoint - origin_sample - window) % step:
            raise ValueError("IAPF_LOCK_GRID_INVALID")
        if self.last_attempt_sample is not None and endpoint <= self.last_attempt_sample:
            return False
        self.last_attempt_sample = endpoint
        if self.global_hz is not None or candidate_hz is None or not np.isfinite(candidate_hz) or not 7 <= candidate_hz <= 13:
            return False
        if self.candidate_endpoints and endpoint - self.candidate_endpoints[-1] < step:
            return False
        self.candidates.append(float(candidate_hz))
        self.candidate_endpoints.append(endpoint)
        if len(self.candidates) == 3:
            self.global_hz = float(np.median(self.candidates))
            self.locked_at_sample = endpoint
            return True
        return False

    def evidence(self, endpoint: int) -> dict:
        locked = self.locked_at_sample is not None and endpoint >= self.locked_at_sample
        return {"iapf_locked": locked, "iapf_hz": self.global_hz if locked else None,
                "iapf_source": "qualified_window_median" if locked else "prior_10hz",
                "provisional_hz": None if locked else 10., "candidate_count":
                    sum(sample <= endpoint for sample in self.candidate_endpoints),
                "locked_at_sample": self.locked_at_sample if locked else None}


class LogEmaState(ScientificState):
    pending: list[float] = Field(default_factory=list, max_length=2)
    log_value: float | None = None
    missing_frames: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def valid_warmup(self):
        if self.log_value is not None and self.pending:
            raise ValueError("EMA_STATE_INVALID: ready state cannot retain warmup")
        return self

    def update_log(self, logged: float | None) -> tuple[float | None, str]:
        if logged is None or not np.isfinite(logged):
            self.missing_frames += 1
            return None, "invalid_power"
        if self.log_value is None:
            values = [*self.pending, float(logged)]
            if len(values) < 3:
                self.pending = values
                return None, "warmup"
            next_value = float(np.mean(values))
        else:
            next_value = .15 * float(logged) + .85 * self.log_value
        with np.errstate(over="ignore", under="ignore"):
            value = float(np.exp(next_value))
        if not np.isfinite(value) or value <= 0:
            self.missing_frames += 1
            return None, "invalid_power"
        self.pending, self.log_value = [], next_value
        return value, "ready"


class StabilityState(ScientificState):
    values: list[float] = Field(default_factory=list, max_length=10)
    missing_frames: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def valid_ratios(self):
        if any(value < 0 for value in self.values):
            raise ValueError("STABILITY_STATE_INVALID: negative power")
        return self

    def update(self, ratio: float | None) -> tuple[float | None, bool]:
        if ratio is None or not np.isfinite(ratio) or ratio < 0:
            self.missing_frames += 1
            return None, False
        self.values = [*self.values, float(ratio)][-10:]
        if len(self.values) < 8:
            return None, False
        mean = float(np.mean(self.values))
        return (1. / (1. + float(np.std(self.values)) / mean), True) if mean > 0 else (None, False)


class IndividualizedMetricState(ScientificState):
    schema_version: Literal["individualized-state-v1"] = "individualized-state-v1"
    generation: int = Field(default=0, ge=0)
    origin_sample: int = Field(ge=0)
    processed_endpoint: int | None = Field(default=None, ge=0)
    iapf: LiveIapfLockState = Field(default_factory=LiveIapfLockState)
    ema: dict[str, LogEmaState] = Field(default_factory=dict)
    stability: dict[str, StabilityState] = Field(default_factory=dict)
    discontinuities: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def bounded_state(self):
        if (set(self.ema) - {"brainbeat", "brainbeat_flat", "Fz", "Pz", "Oz"}
                or set(self.stability) - {"Fz", "Pz", "Oz"}
                or self.processed_endpoint is not None and self.processed_endpoint < self.origin_sample):
            raise ValueError("INDIVIDUALIZED_STATE_INVALID")
        return self

    def reset_history(self) -> None:
        self.ema.clear()
        self.stability.clear()

    def discontinuity(self, origin_sample: int) -> None:
        self.origin_sample, self.processed_endpoint = origin_sample, None
        self.iapf = LiveIapfLockState()
        self.reset_history()
        self.generation += 1
        self.discontinuities += 1
