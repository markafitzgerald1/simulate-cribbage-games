"""Process-local coordination for ladder matches and their lazy imports."""

from dataclasses import dataclass, field
import os
from threading import Lock


@dataclass(eq=False)
class _MatchLocks:
    serial: Lock = field(init=False)
    fork_start: Lock = field(init=False)

    def __post_init__(self) -> None:
        self._reset()
        register = getattr(os, "register_at_fork", None)
        if register is not None:
            register(after_in_child=self._reset)

    def _reset(self) -> None:
        # A child can inherit a lock held by a thread that exists only in its parent.
        self.serial = Lock()
        self.fork_start = Lock()


MATCH_LOCKS = _MatchLocks()
