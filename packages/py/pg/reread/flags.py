"""The closed list of flag codes for the re-reader: the one list in pg.core.flags (04-PIPELINE §6.4).

Kept as a module so the re-readers' `from pg.reread.flags import flag` stays valid; it holds no list of its own
(until 2026-12-02 it was a copy that had fallen two codes behind).
"""

from pg.core.flags import BLOCKING, CODES, check, flag

__all__ = ["BLOCKING", "CODES", "check", "flag"]
