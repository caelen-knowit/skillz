"""The one way the release script ends early: a reason and an exit code."""
from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1
    NOTHING_TO_RELEASE = 10
    VERIFY_FAILED = 11


class Stop(Exception):
    """A reason to end the run. `main` prints it to stderr and exits with `code`."""

    def __init__(self, reason: str, code: ExitCode = ExitCode.ERROR) -> None:
        super().__init__(reason)
        self.code = code
