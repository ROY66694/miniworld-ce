"""MWCE 底座 v0：Testbed / Artifacts 产物目录。

每次动作/测试可以开一个 run 目录，统一落盘：
- ``run.json``：运行元信息（动作、标签、时间、状态）；
- ``events.jsonl``：按时间追加的结构化事件；
- ``artifacts/``：截图、文本、JSON 等实际产物；
- ``result.json``：最终 Result 信封（与 stdout 返回一致）。

默认根目录：环境变量 ``MWCE_TESTBED_DIR``，否则 ``modgen/logs/testbed``。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .result import RESULT_SCHEMA, Result


def default_testbed_root() -> Path:
    env = (os.environ.get("MWCE_TESTBED_DIR") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return (Path(__file__).resolve().parents[1] / "logs" / "testbed").resolve()


def _safe_part(text: str, *, default: str = "item", limit: int = 48) -> str:
    s = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", str(text or "")).strip("_")
    return (s[:limit] or default)


@dataclass
class TestRun:
    """单次测试/动作运行的产物目录句柄。"""

    root: Path
    run_id: str
    action: str
    label: str = ""
    created_at: float = field(default_factory=time.time)
    artifacts: list[str] = field(default_factory=list)
    events_count: int = 0

    @property
    def dir(self) -> Path:
        return self.root / "runs" / self.run_id

    @property
    def events_path(self) -> Path:
        return self.dir / "events.jsonl"

    @property
    def result_path(self) -> Path:
        return self.dir / "result.json"

    @property
    def meta_path(self) -> Path:
        return self.dir / "run.json"

    @property
    def artifacts_dir(self) -> Path:
        return self.dir / "artifacts"

    def ensure(self) -> "TestRun":
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        if not self.meta_path.exists():
            self._write_json_file(
                self.meta_path,
                {
                    "schema": "mwce.testrun.v1",
                    "run_id": self.run_id,
                    "action": self.action,
                    "label": self.label,
                    "created_at": self.created_at,
                    "created_at_text": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.created_at)),
                    "status": "running",
                },
            )
        return self

    def _unique_path(self, directory: Path, filename: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        cand = directory / f"{stem}{suffix}"
        i = 2
        while cand.exists():
            cand = directory / f"{stem}_{i}{suffix}"
            i += 1
        return cand

    @staticmethod
    def _write_json_file(path: Path, obj: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    def _register(self, path: Path) -> str:
        s = str(path.resolve())
        if s not in self.artifacts:
            self.artifacts.append(s)
        return s

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        self.ensure()
        entry = {"ts": time.time(), "ts_text": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **fields}
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.events_count += 1
        return entry

    def add_text(self, name: str, text: str, *, ext: str = ".txt") -> str:
        self.ensure()
        base = _safe_part(name)
        if ext and not base.lower().endswith(ext.lower()):
            base = f"{base}{ext}"
        p = self._unique_path(self.artifacts_dir, base)
        p.write_text(str(text), encoding="utf-8")
        return self._register(p)

    def add_json(self, name: str, obj: Any) -> str:
        self.ensure()
        base = _safe_part(name)
        if not base.lower().endswith(".json"):
            base = f"{base}.json"
        p = self._unique_path(self.artifacts_dir, base)
        self._write_json_file(p, obj)
        return self._register(p)

    def add_file(self, src: str | Path, *, name: str | None = None) -> str:
        self.ensure()
        src_path = Path(src)
        if not src_path.is_file():
            raise FileNotFoundError(f"artifact 源文件不存在: {src_path}")
        filename = name or src_path.name
        filename = _safe_part(Path(filename).stem) + (Path(filename).suffix or src_path.suffix)
        p = self._unique_path(self.artifacts_dir, filename)
        shutil.copy2(src_path, p)
        return self._register(p)

    def write_result(self, result: Result | dict[str, Any]) -> str:
        self.ensure()
        obj = result.to_dict() if isinstance(result, Result) else dict(result)
        self._write_json_file(self.result_path, obj)
        meta = {}
        try:
            meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        meta.update(
            {
                "status": "ok" if obj.get("ok") else "failed",
                "finished_at": time.time(),
                "finished_at_text": time.strftime("%Y-%m-%d %H:%M:%S"),
                "ok": bool(obj.get("ok")),
                "events_count": self.events_count,
                "artifacts": list(self.artifacts),
            }
        )
        self._write_json_file(self.meta_path, meta)
        return str(self.result_path.resolve())

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "root": str(self.root.resolve()),
            "dir": str(self.dir.resolve()),
            "action": self.action,
            "label": self.label,
            "artifacts": list(self.artifacts),
            "events_count": self.events_count,
            "result_path": str(self.result_path.resolve()),
        }


class ArtifactStore:
    """Testbed 产物目录管理器。"""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root).expanduser().resolve() if root else default_testbed_root()

    def new_run(self, action: str, label: str = "") -> TestRun:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        run_id = f"{stamp}_{_safe_part(action, default='action')}_{uuid.uuid4().hex[:6]}"
        if label:
            run_id += f"_{_safe_part(label, default='run', limit=24)}"
        run = TestRun(root=self.root, run_id=run_id, action=str(action), label=str(label or ""))
        return run.ensure()

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        runs_dir = self.root / "runs"
        if not runs_dir.is_dir():
            return []
        dirs = sorted((p for p in runs_dir.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
        out: list[dict[str, Any]] = []
        for d in dirs[: max(1, int(limit))]:
            meta = {}
            try:
                meta = json.loads((d / "run.json").read_text(encoding="utf-8"))
            except Exception:
                meta = {"run_id": d.name, "status": "unknown"}
            meta.setdefault("run_id", d.name)
            meta["dir"] = str(d.resolve())
            out.append(meta)
        return out


Testbed = ArtifactStore
