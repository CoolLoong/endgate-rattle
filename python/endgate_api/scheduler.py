from __future__ import annotations

import asyncio
from datetime import timedelta
from enum import Enum
import inspect
from typing import Awaitable, Callable


class TaskStatus(Enum):
    SCHEDULED = "SCHEDULED"
    CANCELLED = "CANCELLED"
    FINISHED = "FINISHED"


class ScheduledTask:
    def __init__(self, plugin: object, task: asyncio.Task[None]) -> None:
        self._plugin = plugin
        self._task = task
        self._status = TaskStatus.SCHEDULED

    @property
    def plugin(self) -> object:
        return self._plugin

    def status(self) -> TaskStatus:
        if self._status == TaskStatus.CANCELLED:
            return TaskStatus.CANCELLED
        if self._task.done():
            return TaskStatus.CANCELLED if self._task.cancelled() else TaskStatus.FINISHED
        return TaskStatus.SCHEDULED

    def cancel(self) -> None:
        self._status = TaskStatus.CANCELLED
        if not self._task.done():
            self._task.cancel()


TaskCallable = Callable[[], Awaitable[None] | None]


class TaskBuilder:
    def __init__(self, scheduler: Scheduler, plugin: object, runnable: TaskCallable) -> None:
        self._scheduler = scheduler
        self._plugin = plugin
        self._runnable = runnable
        self._delay_s: float = 0.0
        self._repeat_s: float | None = None

    def delay(self, duration: timedelta | float) -> TaskBuilder:
        self._delay_s = duration.total_seconds() if isinstance(duration, timedelta) else float(duration)
        return self

    def repeat(self, duration: timedelta | float) -> TaskBuilder:
        self._repeat_s = duration.total_seconds() if isinstance(duration, timedelta) else float(duration)
        return self

    def clear_delay(self) -> TaskBuilder:
        self._delay_s = 0.0
        return self

    def clear_repeat(self) -> TaskBuilder:
        self._repeat_s = None
        return self

    def schedule(self) -> ScheduledTask:
        return self._scheduler._spawn(self._plugin, self._runnable, self._delay_s, self._repeat_s)


class Scheduler:
    def __init__(self) -> None:
        self._tasks: list[ScheduledTask] = []

    def build_task(self, plugin: object, runnable: TaskCallable) -> TaskBuilder:
        return TaskBuilder(self, plugin, runnable)

    def tasks_by_plugin(self, plugin: object) -> list[ScheduledTask]:
        return [t for t in self._tasks if t.plugin is plugin and t.status() == TaskStatus.SCHEDULED]

    def _spawn(
        self,
        plugin: object,
        runnable: TaskCallable,
        delay_s: float,
        repeat_s: float | None,
    ) -> ScheduledTask:
        async def _runner() -> None:
            if delay_s > 0:
                await asyncio.sleep(delay_s)
            while True:
                res = runnable()
                if inspect.isawaitable(res):
                    await res
                if repeat_s is None:
                    break
                await asyncio.sleep(repeat_s)

        handle = ScheduledTask(plugin, asyncio.create_task(_runner()))
        self._tasks.append(handle)
        return handle

    def cancel_all(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
