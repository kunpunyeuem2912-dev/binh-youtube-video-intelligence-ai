"""Sổ đăng ký handler job.

Tách khỏi `app.worker` để tránh import vòng và tránh hai bản `HANDLERS` khác nhau khi
worker chạy bằng `python -m app.worker` (module `__main__` khác `app.worker`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.models.ops import BackgroundJob

Handler = Callable[[Any, BackgroundJob], Awaitable[None]]
HANDLERS: dict[str, Handler] = {}
_loaded = False


def register_handler(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


def load_handlers() -> None:
    global _loaded
    if _loaded:
        return
    from app.jobs import analysis_jobs
    from app.services.analyses import ANALYSIS_JOB_KIND

    register_handler(ANALYSIS_JOB_KIND, analysis_jobs.handle_analysis_run)
    _loaded = True


def get_handler(kind: str) -> Handler | None:
    return HANDLERS.get(kind)


__all__ = ["HANDLERS", "Handler", "get_handler", "load_handlers", "register_handler"]
