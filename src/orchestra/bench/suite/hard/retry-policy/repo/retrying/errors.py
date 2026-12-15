class RetryError(Exception):
    """Gave up retrying. ``__cause__`` is the last exception."""

    def __init__(self, attempts: int) -> None:
        super().__init__(f"gave up after {attempts} attempt(s)")
        self.attempts = attempts
