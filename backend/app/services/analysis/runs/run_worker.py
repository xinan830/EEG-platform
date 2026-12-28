"""Fixed, lane-isolated execution workers with bounded native parallelism."""

from __future__ import annotations

import threading
from typing import Any

from threadpoolctl import threadpool_limits


class RunWorker:
    def __init__(self, queue: Any):
        self.queue = queue
        self._wake = threading.Event()
        self._stop = getattr(queue, "worker_stop", threading.Event())
        self._lifecycle_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._native_limits: Any = None
        self._state_lock = threading.Lock()
        self._active_workers = 0

    def start(self) -> None:
        with self._lifecycle_lock:
            if any(thread.is_alive() for thread in self._threads):
                return
            self._stop.clear()
            self._threads = []
            try:
                with self._state_lock:
                    self._native_limits = threadpool_limits(limits=1)
                    for lane in ("interactive", "batch"):
                        thread = threading.Thread(target=self._loop, args=(lane,),
                                                  name=f"analysis-{lane}-worker", daemon=True)
                        thread.start()
                        self._threads.append(thread)
                        self._active_workers += 1
            except BaseException:
                self._drain()
                raise

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._drain()

    def _drain(self) -> None:
        self._stop.set()
        self._wake.set()
        # Never tear down queue dependencies while an admitted job still owns them.
        for thread in self._threads:
            thread.join()
        with self._state_lock:
            self._restore_if_idle()

    def _restore_if_idle(self) -> None:
        if self._active_workers == 0 and self._native_limits is not None:
            self._native_limits.restore_original_limits()
            self._native_limits = None

    def _loop(self, lane: str) -> None:
        try:
            while not self._stop.is_set():
                while not self._stop.is_set() and self.queue.process_next(lane) is not None:
                    pass
                self._wake.wait(0.25)
                self._wake.clear()
        finally:
            with self._state_lock:
                self._active_workers -= 1
                self._restore_if_idle()
