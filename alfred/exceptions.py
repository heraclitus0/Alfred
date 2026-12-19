class AlfredError(Exception):
    """Base class for errors Alfred expects and reports to the user."""


class InvalidModeTransition(AlfredError):
    pass


class ApprovalRequired(AlfredError):
    """An action needs the user's explicit approval before it can run."""


class ActionBlocked(AlfredError):
    """An action was refused by the safety guard (kill switch, policy, red line)."""


class LLMError(AlfredError):
    """The language model backend failed or returned nothing usable."""
