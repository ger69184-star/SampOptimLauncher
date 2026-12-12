"""Фоновые задачи: потоки + доставка результатов в Tk через очередь.

Главное правило: никаких прямих вызовов виджетов из рабочих потоков —
результаты кладутся в очередь и разбираются в главном потоке через
``after`` (в тестах — вручную через ``pump()``).
"""

from __future__ import annotations

import queue
import threading
import traceback
from collections.abc import Callable
from typing import Any

PUMP_INTERVAL_MS = 80


class JobRunner:
    """Запуск задач в потоках с колбэками в главном потоке."""

    def __init__(self, root: Any) -> None:
        self.root = root
        self._queue: queue.Queue[tuple] = queue.Queue()
        self._alive = True
        self._active = 0
        self._lock = threading.Lock()
        self._pump_scheduled = False
        self._idle_callbacks: list[Callable[[], None]] = []
        self._schedule_pump()

    # -- планирование ------------------------------------------------------

    def _schedule_pump(self) -> None:
        if not self._alive or self._pump_scheduled:
            return
        self._pump_scheduled = True
        try:
            self.root.after(PUMP_INTERVAL_MS, self._on_pump_timer)
        except Exception:
            self._pump_scheduled = False

    def _on_pump_timer(self) -> None:
        self._pump_scheduled = False
        self.pump()
        self._schedule_pump()

    def post(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Выполнить fn в главном потоке при ближайшем pump."""
        self._queue.put(("call", fn, args, kwargs))

    def submit(
        self,
        work: Callable[..., Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        name: str = "job",
    ) -> threading.Thread:
        """Запускает work() в потоке; on_done/on_error вызываются в Tk-потоке.

        work может принимать progress-колбэк первым аргументом, если
        передан ``on_progress``.
        """
        with self._lock:
            self._active += 1

        def worker() -> None:
            try:
                if on_progress is not None:
                    result = work(on_progress)
                else:
                    result = work()
            except BaseException as exc:  # noqa: BLE001 — покажем пользователю
                traceback.print_exc()
                self._queue.put(("error", on_error, (exc,), {}))
            else:
                self._queue.put(("done", on_done, (result,), {}))
            finally:
                with self._lock:
                    self._active -= 1
                    if self._active == 0:
                        for cb in list(self._idle_callbacks):
                            self._queue.put(("call", cb, (), {}))
                        self._idle_callbacks.clear()

        thread = threading.Thread(target=worker, name=name, daemon=True)
        thread.start()
        return thread

    def call_soon(self, fn: Callable[..., Any], *args: Any) -> None:
        self.post(fn, *args)

    def on_idle(self, callback: Callable[[], None]) -> None:
        """Выполнить, когда не останется активных задач (в Tk-потоке)."""
        with self._lock:
            if self._active == 0:
                self.post(callback)
            else:
                self._idle_callbacks.append(callback)

    @property
    def active_jobs(self) -> int:
        with self._lock:
            return self._active

    def pump(self) -> int:
        """Разбирает очередь; возвращает число выполненных колбэков."""
        count = 0
        while True:
            try:
                kind, target, args, kwargs = self._queue.get_nowait()
            except queue.Empty:
                break
            count += 1
            if kind in ("call", "done") and target is not None:
                try:
                    target(*args, **kwargs)
                except Exception:
                    traceback.print_exc()
            elif kind == "error" and target is not None:
                try:
                    target(*args)  # args здесь — (исключение,)
                except Exception:
                    traceback.print_exc()
            elif kind == "error":
                # Обработчика нет — тихо логируем.
                exc = args[0]
                traceback.print_exception(type(exc), exc, exc.__traceback__)
        return count

    def wait_idle(self, timeout: float = 15.0) -> bool:
        """Для тестов: ждёт завершения задач (pump при этом не нужен)."""
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.active_jobs == 0:
                # Дать очереди «доехать».
                time.sleep(0.05)
                if self.active_jobs == 0:
                    return True
            time.sleep(0.02)
        return False

    def shutdown(self) -> None:
        self._alive = False
