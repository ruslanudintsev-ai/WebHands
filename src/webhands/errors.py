"""Shared exceptions for WebHands."""


class WebHandsError(Exception):
    """Base class for all WebHands errors."""


class ConfigError(WebHandsError):
    """Invalid task specification or configuration."""


class TabError(WebHandsError):
    """Target tab could not be selected."""


class TabNotFoundError(TabError):
    pass


class TabAmbiguousError(TabError):
    pass


class PolicyBlockedError(WebHandsError):
    """An action violated the URL/origin or privacy policy."""


class ApprovalRequiredError(WebHandsError):
    """An action requires explicit human approval (publish, delete, pay, ...)."""

    def __init__(self, message: str, *, approval: dict | None = None):
        super().__init__(message)
        self.approval = approval


class ToolInputError(WebHandsError):
    """The model passed invalid arguments to a tool."""


class SecretAccessError(WebHandsError):
    """A secret is unknown or not allowed on the current origin."""


class ModelError(WebHandsError):
    """The LLM endpoint failed or returned an invalid response."""
