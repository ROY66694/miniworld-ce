"""测试环境持久化：实例/快照、预设（稀疏模板）、清理记录。

- 默认根目录：环境变量 ``MWCE_TESTENV_DIR``，否则 ``modgen/logs/testenv``；
- 实例 id = ``<name>@v<version>``；同名多版本用简称引用时必须明确版本，否则报 ambiguous；
- kept 快照不可变：update/freeze 之外的修改拒绝；预设独立管理，不受 env delete 影响；
- 所有写文件原子替换（临时文件 + os.replace），清理记录追加 JSONL。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from .blocks import BlockResolver
from .errors import TestEnvError
from .planner import EnvPlan, plan_env
from .spec import EnvSpec
from .version import INSTANCE_SCHEMA, PRESET_SCHEMA, STORE_SCHEMA, TESTENV_VERSION


PRESET_FIELDS = (
    "name", "inner", "enclosure", "materials", "protection", "lighting",
    "moblock", "time", "weather", "player", "objects", "entities", "action", "actions", "cleanup", "experimental",
)


def default_testenv_dir() -> Path:
    env = (os.environ.get("MWCE_TESTENV_DIR") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return (Path(__file__).resolve().parents[1] / "logs" / "testenv").resolve()


def _atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise TestEnvError(
            "store_corrupt",
            f"读取存储文件失败: {path} ({type(exc).__name__}: {exc})",
            hint="检查文件是否被截断；必要时备份后移除损坏文件",
            detail={"path": str(path)},
        ) from exc


def _deep_merge(base: Any, override: Any) -> Any:
    """调用参数覆盖预设：dict 递归合并，数组/标量整体替换。"""
    if isinstance(base, dict) and isinstance(override, dict):
        out = copy.deepcopy(base)
        for k, v in override.items():
            out[k] = _deep_merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(override)


def _norm_fields(value: Any, *, flag: str) -> list[str]:
    if isinstance(value, str):
        out = [x.strip() for x in re.split(r"[,\s]+", value) if x.strip()]
    elif isinstance(value, (list, tuple)):
        out = [str(x).strip() for x in value if str(x).strip()]
    elif value is None:
        return []
    else:
        raise TestEnvError("invalid_param", f"{flag} 必须是字段名列表或逗号分隔字符串")
    unknown = [x for x in out if x not in PRESET_FIELDS]
    if unknown:
        raise TestEnvError(
            "unsupported_field",
            f"{flag} 含未知字段: {unknown}",
            hint=f"可用字段: {', '.join(PRESET_FIELDS)}",
            detail={"flag": flag, "unknown": unknown},
        )
    return out


def _validate_preset_name(name: Any) -> str:
    s = str(name or "").strip()
    if not s or not re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]+", s) or len(s) > 48:
        raise TestEnvError("invalid_param", f"预设名非法: {name!r}", hint="使用字母/数字/下划线/连字符/中文，<=48 字符")
    return s


class EnvStore:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root).expanduser().resolve() if root else default_testenv_dir()

    # ------------------------------------------------------------------ #
    # 通用存储
    # ------------------------------------------------------------------ #
    @property
    def instances_path(self) -> Path:
        return self.root / "instances.json"

    @property
    def presets_path(self) -> Path:
        return self.root / "presets.json"

    @property
    def cleanup_log_path(self) -> Path:
        return self.root / "cleanup.jsonl"

    def _load_instances_doc(self) -> dict[str, Any]:
        doc = _read_json(self.instances_path, {"schema": STORE_SCHEMA, "instances": {}})
        if not isinstance(doc, dict) or not isinstance(doc.get("instances"), dict):
            raise TestEnvError("store_corrupt", f"instances.json 结构异常: {self.instances_path}")
        doc.setdefault("schema", STORE_SCHEMA)
        return doc

    def _save_instances_doc(self, doc: dict[str, Any]) -> None:
        doc["schema"] = STORE_SCHEMA
        doc["updated_at"] = time.time()
        _atomic_write_json(self.instances_path, doc)

    def _load_presets_doc(self) -> dict[str, Any]:
        doc = _read_json(self.presets_path, {"schema": PRESET_SCHEMA, "presets": {}})
        if not isinstance(doc, dict) or not isinstance(doc.get("presets"), dict):
            raise TestEnvError("store_corrupt", f"presets.json 结构异常: {self.presets_path}")
        doc.setdefault("schema", PRESET_SCHEMA)
        return doc

    def _save_presets_doc(self, doc: dict[str, Any]) -> None:
        doc["schema"] = PRESET_SCHEMA
        doc["updated_at"] = time.time()
        _atomic_write_json(self.presets_path, doc)

    # ------------------------------------------------------------------ #
    # 实例/快照
    # ------------------------------------------------------------------ #
    def _all_instances(self) -> dict[str, dict[str, Any]]:
        return self._load_instances_doc()["instances"]

    def list_instances(self, *, state: str | None = None) -> list[dict[str, Any]]:
        items = list(self._all_instances().values())
        if state:
            items = [r for r in items if r.get("state") == state]
        return sorted(items, key=lambda r: (r.get("name", ""), int(r.get("version", 0))))

    def _resolve_record(self, records: dict[str, dict[str, Any]], ref: Any) -> dict[str, Any] | None:
        s = str(ref or "").strip()
        if not s:
            raise TestEnvError("invalid_param", "环境引用不能为空")
        if s in records:
            return records[s]
        matches = [r for r in records.values() if r.get("name") == s]
        if not matches:
            return None
        if len(matches) > 1:
            ids = sorted(r.get("id", "") for r in matches)
            raise TestEnvError(
                "ambiguous_instance",
                f"环境名 {s!r} 有多个版本，必须明确版本/完整 id",
                hint=f"候选: {', '.join(ids)}",
                detail={"ref": s, "candidates": ids},
            )
        return matches[0]

    def get_instance(self, ref: Any) -> dict[str, Any] | None:
        return copy.deepcopy(self._resolve_record(self._all_instances(), ref))

    get = get_instance

    def next_version(self, name: str) -> int:
        matches = [int(r.get("version", 0)) for r in self._all_instances().values() if r.get("name") == name]
        return (max(matches) + 1) if matches else 1

    def create_instance(
        self,
        spec: EnvSpec | dict[str, Any],
        origin: Any,
        *,
        plan: EnvPlan | None = None,
        resolver: BlockResolver | None = None,
        world_id: Any = None,
        owid: Any = None,
        baseline: dict[str, Any] | None = None,
        runtime: dict[str, Any] | None = None,
        state: str = "active",
        name: str | None = None,
        cleanup_policy: str | None = None,
    ) -> dict[str, Any]:
        """落一条实例/快照记录；默认自动生成 plan。"""
        if state not in ("active", "kept"):
            raise TestEnvError("invalid_param", f"非法实例状态: {state!r}")
        spec_obj = spec if isinstance(spec, EnvSpec) else EnvSpec.from_dict(spec)
        if cleanup_policy is None:
            cleanup_policy = spec_obj.cleanup
        if cleanup_policy not in ("all", "keep"):
            raise TestEnvError("invalid_param", f"cleanup_policy 非法: {cleanup_policy!r}", hint="all | keep")
        if name:
            nm = str(name).strip()
            if not re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]+", nm) or len(nm) > 48:
                raise TestEnvError("invalid_param", f"环境名非法: {name!r}")
            spec_obj.name = nm
        plan_obj = plan if plan is not None else plan_env(spec_obj, origin, resolver=resolver)
        doc = self._load_instances_doc()
        records = doc["instances"]
        version = max([int(r.get("version", 0)) for r in records.values() if r.get("name") == spec_obj.name] + [0]) + 1
        inst_id = f"{spec_obj.name}@v{version}"
        now = time.time()
        plan_dict = plan_obj.to_dict(include_ops=False)
        rec: dict[str, Any] = {
            "schema": INSTANCE_SCHEMA,
            "id": inst_id,
            "name": spec_obj.name,
            "version": version,
            "state": state,
            "immutable": state == "kept",
            "world_id": world_id,
            "owid": owid,
            "origin": list(plan_obj.frame.origin.int_tuple()),
            "outer_local": plan_obj.frame.outer_bounds_local(),
            "outer_world": plan_obj.frame.outer_bounds_world(),
            "frame": plan_obj.frame.to_dict(),
            "spec": spec_obj.to_dict(),
            "materials": plan_dict["materials"],
            "objects": plan_dict["objects"],
            "entities": plan_dict.get("entities", []),
            "player": plan_dict["player"],
            "stations_local": plan_dict.get("stations_local", {}),
            "stations_world": plan_dict.get("stations_world", {}),
            "cleanup_policy": cleanup_policy,
            "state_plan": plan_dict["state_plan"],
            "summary": plan_dict["summary"],
            "blocks": [
                {
                    "op": op.op,
                    "role": op.role,
                    "local": list(op.local),
                    "world": list(op.world),
                    "block_id": int(op.block.id),
                    "object": op.object_name,
                    "part_index": op.part_index,
                }
                for op in plan_obj.build_ops
            ],
            "clear_range": {
                "outer_world": plan_obj.frame.outer_bounds_world(),
                "count": len(plan_obj.clear_ops),
            },
            "baseline": copy.deepcopy(baseline or {}),
            "runtime": copy.deepcopy(runtime or {}),
            "testenv_version": TESTENV_VERSION,
            "created_at": now,
            "created_at_text": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "updated_at": now,
        }
        if state == "kept":
            rec["kept_at"] = now
        records[inst_id] = rec
        self._save_instances_doc(doc)
        return copy.deepcopy(rec)

    def update_instance(self, rec: dict[str, Any]) -> dict[str, Any]:
        inst_id = str((rec or {}).get("id") or "")
        doc = self._load_instances_doc()
        records = doc["instances"]
        cur = records.get(inst_id)
        if cur is None:
            raise TestEnvError("not_found", f"实例不存在: {inst_id!r}")
        if cur.get("immutable") or cur.get("state") == "kept":
            raise TestEnvError("snapshot_immutable", f"快照 {inst_id} 不可变，拒绝修改", hint="重新建新版本实例")
        new_rec = copy.deepcopy(rec)
        new_rec["updated_at"] = time.time()
        records[inst_id] = new_rec
        self._save_instances_doc(doc)
        return copy.deepcopy(new_rec)

    def freeze_instance(self, ref: Any) -> dict[str, Any]:
        """把 active 实例冻结为不可变快照（state=kept）。"""
        doc = self._load_instances_doc()
        records = doc["instances"]
        rec = self._resolve_record(records, ref)
        if rec is None:
            raise TestEnvError("not_found", f"找不到环境: {ref!r}")
        if rec.get("state") == "kept":
            return copy.deepcopy(rec)
        rec["state"] = "kept"
        rec["immutable"] = True
        rec["kept_at"] = time.time()
        rec["updated_at"] = rec["kept_at"]
        self._save_instances_doc(doc)
        return copy.deepcopy(rec)

    def delete_instance(self, ref: Any) -> dict[str, Any] | None:
        doc = self._load_instances_doc()
        records = doc["instances"]
        rec = self._resolve_record(records, ref)
        if rec is None:
            return None
        inst_id = rec["id"]
        del records[inst_id]
        self._save_instances_doc(doc)
        return copy.deepcopy(rec)

    def reactivate_instance(self, ref: Any) -> dict[str, Any]:
        """把 kept 快照重新激活为 active 实例（快照的方块/声明内容不改，只改运行态）。"""
        doc = self._load_instances_doc()
        records = doc["instances"]
        rec = self._resolve_record(records, ref)
        if rec is None:
            raise TestEnvError("not_found", f"找不到实例/快照: {ref!r}")
        if rec.get("state") == "active":
            return copy.deepcopy(rec)
        now = time.time()
        rec["state"] = "active"
        rec["immutable"] = False
        rec["activated_at"] = now
        rec["updated_at"] = now
        self._save_instances_doc(doc)
        return copy.deepcopy(rec)

    def active_instances(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(r) for r in self._all_instances().values() if r.get("state") == "active"]

    # ------------------------------------------------------------------ #
    # 预设：稀疏模板
    # ------------------------------------------------------------------ #
    def list_presets(self, *, include_builtin: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        doc = self._load_presets_doc()
        out: list[dict[str, Any]] = []
        for name, rec in sorted(doc["presets"].items()):
            item = {
                "name": name,
                "revision": rec.get("revision", 1),
                "saved_fields": list(rec.get("saved_fields") or []),
                "unspecified": list(rec.get("unspecified") or []),
                "source": "user",
                "updated_at": rec.get("updated_at"),
            }
            if rec.get("title"):
                item["title"] = rec.get("title")
            if rec.get("description"):
                item["description"] = rec.get("description")
            out.append(item)
        for name, rec in sorted((include_builtin or {}).items()):
            if name in doc["presets"]:
                continue  # 同名用户预设优先展示；内置另用 source 区分保存
            item = {
                "name": name,
                "revision": rec.get("revision", 1),
                "saved_fields": list(rec.get("saved_fields") or []),
                "unspecified": list(rec.get("unspecified") or []),
                "source": "builtin",
                "updated_at": rec.get("updated_at"),
            }
            if rec.get("title"):
                item["title"] = rec.get("title")
            if rec.get("description"):
                item["description"] = rec.get("description")
            out.append(item)
        return out

    def save_preset(
        self,
        name: str,
        spec: EnvSpec | dict[str, Any],
        *,
        include: Any = None,
        exclude: Any = None,
    ) -> dict[str, Any]:
        """把一套完整 EnvSpec 抽成稀疏预设；include/exclude 只能二选一。"""
        if include is not None and exclude is not None:
            raise TestEnvError("conflict", "include 与 exclude 只能二选一", hint="要保存哪些字段用 include，要排除哪些用 exclude")
        preset_name = _validate_preset_name(name)
        spec_obj = spec if isinstance(spec, EnvSpec) else EnvSpec.from_dict(spec)
        rep = spec_obj.validate()
        if not rep.ok:
            raise TestEnvError("validation_failed", "要保存的环境声明本身校验失败", detail=rep.to_dict())
        full = spec_obj.to_dict()
        inc = _norm_fields(include, flag="include")
        exc = _norm_fields(exclude, flag="exclude")
        if include is not None:
            saved = [f for f in PRESET_FIELDS if f in inc]
            if not saved:
                raise TestEnvError("invalid_param", "include 不能为空", hint=f"可选字段: {', '.join(PRESET_FIELDS)}")
        elif exclude is not None:
            saved = [f for f in PRESET_FIELDS if f not in exc]
        else:
            saved = list(PRESET_FIELDS)
        sparse = {f: copy.deepcopy(full[f]) for f in saved if f in full and full[f] is not None}
        # 未保存字段统一视为 unspecified：模板文件里显式记，实例化时缺失走默认
        sparse["_unspecified"] = [f for f in PRESET_FIELDS if f not in saved]
        doc = self._load_presets_doc()
        old = doc["presets"].get(preset_name)
        revision = int((old or {}).get("revision", 0)) + 1
        now = time.time()
        rec = {
            "schema": PRESET_SCHEMA,
            "name": preset_name,
            "revision": revision,
            "source": "user",
            "saved_fields": saved,
            "unspecified": [f for f in PRESET_FIELDS if f not in saved],
            "spec": {k: v for k, v in sparse.items() if k != "_unspecified"},
            "created_at": (old or {}).get("created_at", now),
            "updated_at": now,
        }
        doc["presets"][preset_name] = rec
        self._save_presets_doc(doc)
        return copy.deepcopy(rec)

    def get_preset(self, name: str, *, include_builtin: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
        preset_name = _validate_preset_name(name)
        doc = self._load_presets_doc()
        rec = doc["presets"].get(preset_name) or (include_builtin or {}).get(preset_name)
        return copy.deepcopy(rec) if rec else None

    def delete_preset(self, name: str) -> bool:
        preset_name = _validate_preset_name(name)
        doc = self._load_presets_doc()
        existed = preset_name in doc["presets"]
        if existed:
            del doc["presets"][preset_name]
            self._save_presets_doc(doc)
        return existed

    def instantiate_preset(
        self,
        name: str,
        overrides: dict[str, Any] | None = None,
        *,
        include_builtin: dict[str, dict[str, Any]] | None = None,
        resolver: BlockResolver | None = None,
    ) -> EnvSpec:
        """调用参数 > 预设已保存字段 > 系统默认；数组整体替换。"""
        preset_name = _validate_preset_name(name)
        rec = self.get_preset(preset_name, include_builtin=include_builtin)
        if rec is None:
            raise TestEnvError("preset_not_found", f"找不到预设: {preset_name!r}", hint="用 preset list 查看已有预设")
        merged = copy.deepcopy(rec.get("spec") or {})
        if overrides is not None:
            if not isinstance(overrides, dict):
                raise TestEnvError("invalid_type", "overrides 必须是对象")
            merged = _deep_merge(merged, overrides)
        if "inner" not in merged:
            raise TestEnvError(
                "missing_required",
                f"预设 {preset_name} 没有保存 inner，调用时也没有覆盖",
                hint="传 overrides={'inner': {...}}，或保存预设时 include inner",
                detail={"preset": preset_name, "missing": ["inner"]},
            )
        spec = EnvSpec.from_dict(merged)
        rep = spec.validate(resolver)
        if not rep.ok:
            first = rep.errors[0] if rep.errors else {}
            raise TestEnvError("validation_failed", f"预设实例化后校验失败: {first.get('message') or ''}", detail=rep.to_dict())
        return spec

    # ------------------------------------------------------------------ #
    # 清理记录
    # ------------------------------------------------------------------ #
    def append_cleanup(self, record: dict[str, Any]) -> dict[str, Any]:
        entry = {"ts": time.time(), "ts_text": time.strftime("%Y-%m-%d %H:%M:%S"), **copy.deepcopy(record)}
        self.root.mkdir(parents=True, exist_ok=True)
        with self.cleanup_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def list_cleanup(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.cleanup_log_path.is_file():
            return []
        lines = self.cleanup_log_path.read_text(encoding="utf-8").splitlines()
        out: list[dict[str, Any]] = []
        for line in lines[-max(1, int(limit)):]:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        return out
