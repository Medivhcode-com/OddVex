"""Sync and settlement inbox (F02).

Which dates each sync account imported, and three kinds of exception: gaps, likely
duplicates and grading disagreements. Exceptions are computed on every read by one pure
detector (:mod:`.detect`) and never stored; a confirmed correction or a dismissal is
stored with what undoing it needs (:mod:`.corrections`). Later items read the open
exceptions through :func:`.service.open_exceptions`. See ``docs/features/f02.md``.
"""
