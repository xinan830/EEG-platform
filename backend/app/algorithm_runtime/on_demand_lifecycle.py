"""Public runtime exports of the shared window state contract."""

from app.core.dynamic_window import TERMINAL_WINDOW_STATES, can_transition, require_transition

__all__ = ["TERMINAL_WINDOW_STATES", "can_transition", "require_transition"]
