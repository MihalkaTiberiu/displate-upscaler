"""Errors the print pipeline can raise."""


class UpscaleError(RuntimeError):
    """A picture could not be made into a print file."""


class Cancelled(Exception):
    """The person stopped the batch."""
