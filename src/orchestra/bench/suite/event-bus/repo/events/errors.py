class EmitError(Exception):
    def __init__(self, errors: list[BaseException]) -> None:
        super().__init__(f"{len(errors)} handler(s) failed")
        self.errors = errors
