"""Stable errors raised before or during algorithm execution."""

from __future__ import annotations

from app.core.dynamic_window import AlgorithmRuntimeError, DynamicWindowCapacityExceededError


class UnknownAlgorithmError(AlgorithmRuntimeError):
    code = "ALGORITHM_NOT_FOUND"


class DuplicateAlgorithmError(AlgorithmRuntimeError):
    code = "ALGORITHM_DUPLICATE"


class AmbiguousAlgorithmVersionError(AlgorithmRuntimeError):
    code = "ALGORITHM_VERSION_REQUIRED"


class RetiredAlgorithmVersionError(AlgorithmRuntimeError):
    code = "ALGORITHM_VERSION_RETIRED"


class UnsupportedAlgorithmModeError(AlgorithmRuntimeError):
    code = "ALGORITHM_MODE_UNSUPPORTED"


class InvalidAlgorithmResultError(AlgorithmRuntimeError, ValueError):
    code = "ALGORITHM_RESULT_INVALID"


class UnsupportedDynamicWindowCapabilityError(AlgorithmRuntimeError):
    code = "ON_DEMAND_CAPABILITY_UNSUPPORTED"


class InvalidAnalysisWindowError(AlgorithmRuntimeError):
    code = "ANALYSIS_WINDOW_INVALID"


class DynamicWindowIdentityConflictError(AlgorithmRuntimeError):
    code = "WINDOW_IDENTITY_CONFLICT"


class DynamicWindowProjectForbiddenError(AlgorithmRuntimeError):
    code = "WINDOW_PROJECT_FORBIDDEN"


class DynamicWindowCursorInvalidError(AlgorithmRuntimeError):
    code = "WINDOW_CURSOR_INVALID"


class DynamicWindowResultCorruptError(AlgorithmRuntimeError, ValueError):
    code = "WINDOW_RESULT_CORRUPT"


class DynamicWindowResourceExceededError(AlgorithmRuntimeError):
    code = "WINDOW_RESOURCE_EXCEEDED"
