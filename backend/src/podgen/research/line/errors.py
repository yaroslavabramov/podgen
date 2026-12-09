"""How one submitted turn can fail, by what is known about the provider's work."""


class Rejected(Exception):
    """The provider answered with an error: nothing was generated or charged."""

    def __init__(self, status, message, *, transient):
        super().__init__(f"{status}: {message}")
        self.status, self.message, self.transient = status, message, transient


class Unknown(Exception):
    """No answer arrived: the turn may have been generated and charged."""
