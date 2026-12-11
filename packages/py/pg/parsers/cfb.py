"""The OLE2 container reader lives in pg.core.cfb (the docread sandbox image needs it without the other readers)."""

from pg.core.cfb import CFBError, CompoundFile  # noqa: F401
