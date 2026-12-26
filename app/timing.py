import logging
from contextlib import contextmanager
from time import perf_counter


@contextmanager
def measure_time(stage: str, video_id: int | None = None):
    started = perf_counter()
    success = False

    try:
        yield
        success = True
    finally:
        elapsed = perf_counter() - started

        logging.info(
            "Video %s | %s | %s | %.2f sec",
            video_id,
            stage,
            "completed" if success else "failed",
            elapsed,
        )