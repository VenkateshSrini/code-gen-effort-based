"""Typed exceptions. Entry points turn them into one clear message, never a stack trace."""


class ConfigError(Exception):
    """Invalid or missing configuration, spec or tool."""


class UnsupportedProviderError(Exception):
    """The provider has no verified model builder in this template."""


class RequestLimitError(Exception):
    """A run made more model requests than AGENT_MAX_REQUESTS allows."""
