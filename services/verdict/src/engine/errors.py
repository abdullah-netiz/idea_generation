"""Engine errors. Every invalid input raises EngineInputError (the API maps it to 422)."""


class EngineInputError(ValueError):
    """The request cannot be decided because an input is invalid (not a lack of evidence)."""
