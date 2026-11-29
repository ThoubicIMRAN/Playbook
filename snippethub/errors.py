"""Domain errors. Messages are safe to show to end users."""


class HubError(Exception):
    """Base class for expected, user-presentable failures."""


class ValidationError(HubError, ValueError):
    """Input failed validation."""


class PermissionDenied(HubError):
    """The actor may not perform this action."""


class NotFound(HubError):
    """The entity does not exist *or the actor may not see it* (deliberately indistinguishable)."""


class Conflict(HubError):
    """The entity changed since the actor loaded it."""
