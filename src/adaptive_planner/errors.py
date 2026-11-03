"""Typed exceptions. Entry points convert them to one clear message."""


class ConfigError(Exception):
    """Invalid or missing configuration or config file."""


class ProviderError(Exception):
    """A provider call (such as listing models) failed."""


class UnsupportedProviderError(Exception):
    """A provider or framework combination is not supported."""


class PlanValidationError(Exception):
    """A plan failed validation."""


class PublishError(Exception):
    """Publishing to GitHub failed."""


class PlanNotFoundError(Exception):
    """No saved plan has this id."""
