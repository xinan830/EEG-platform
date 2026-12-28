"""Pydantic contracts for local T1 MRI display registration."""

from __future__ import annotations

from math import isclose, sqrt

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Grid(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    shape: tuple[int, int, int]
    affine: list[list[float]] = Field(max_length=4)
    data: str = Field(max_length=1900000)


class Registration(BaseModel):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    template_sha256: str
    template: Grid
    native: Grid


class MappingResult(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    digest: str
    version: str
    affine: list[list[float]]
    score: float = Field(ge=.48, le=1.000001)
    coverage: float = Field(ge=.985, le=1)

    @field_validator("affine")
    @classmethod
    def validate_transform(cls, value: list[list[float]]) -> list[list[float]]:
        """A display registration is a proper rotation with positive axis scales."""
        if len(value) != 4 or any(len(row) != 4 for row in value) or value[3] != [0, 0, 0, 1]:
            raise ValueError("Expected a homogeneous 4x4 transform")
        a, b, c = (row[:3] for row in value[:3])
        scales = [sqrt(sum(x * x for x in col)) for col in zip(a, b, c)]
        if any(not .805 - 1e-9 <= scale <= 1.195 + 1e-9 for scale in scales):
            raise ValueError("Invalid registration scale")
        determinant = sum(a[i] * (b[(i+1)%3] * c[(i+2)%3] - b[(i+2)%3] * c[(i+1)%3])
                          for i in range(3))
        if not isclose(determinant, scales[0] * scales[1] * scales[2], rel_tol=1e-9):
            raise ValueError("Invalid registration orientation")
        return value
