# -*- coding: utf-8 -*-
"""后台任务（下载 / 启动 / 补全），供前端轮询进度。"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from typing import Any, Callable, Dict, List, Optional


class Task:
    def __init__(self, kind: str, title: str):
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.title = title
        self.status = "running"
        self.progress: Dict[str, Any] = {}
        self.logs: List[str] = []
        self.result: Any = None
        self.error = ""
        self.startedAt = time.time()
        self.endedAt = 0.0
        self._lock = threading.Lock()

    def log(self, msg: str) -> None:
        with self._lock:
            self.logs.append(f"[{time.strftime('%H:%M:%S')}] {msg}")
            if len(self.logs) > 1500:
                del self.logs[:500]

    def set_progress(self, p: Dict[str, Any]) -> None:
        with self._lock:
            self.progress.update(p or {})

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "id": self.id, "kind": self.kind, "title": self.title, "status": self.status,
                "progress": dict(self.progress), "logs": self.logs[-200:], "result": self.result,
                "error": self.error, "startedAt": self.startedAt, "endedAt": self.endedAt,
                "elapsed": round((self.endedAt or time.time()) - self.startedAt, 1),
            }


class TaskManager:
    def __init__(self):
        self.tasks: Dict[str, Task] = {}
        self._lock = threading.Lock()

    def start(self, kind: str, title: str, fn: Callable[[Task], Any]) -> Dict[str, Any]:
        t = Task(kind, title)
        with self._lock:
            self.tasks[t.id] = t
            # 只保留最近 40 个
            if len(self.tasks) > 40:
                for k in sorted(self.tasks, key=lambda x: self.tasks[x].startedAt)[:10]:
                    self.tasks.pop(k, None)

        def runner():
            try:
                t.result = fn(t)
                t.status = "done"
            except Exception as e:  # noqa: BLE001
                t.status = "error"
                t.error = str(e)
                t.log(f"失败：{e}")
                traceback.print_exc()
            finally:
                t.endedAt = time.time()

        threading.Thread(target=runner, daemon=True).start()
        return t.snapshot()

    def get(self, tid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            t = self.tasks.get(tid)
        return t.snapshot() if t else None

    def latest(self) -> List[Dict[str, Any]]:
        with self._lock:
            vals = list(self.tasks.values())
        vals.sort(key=lambda x: x.startedAt, reverse=True)
        return [v.snapshot() for v in vals[:10]]


TASKS = TaskManager()