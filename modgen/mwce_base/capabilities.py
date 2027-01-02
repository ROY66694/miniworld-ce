"""MWCE 底座 v0：能力注册表（Capability Registry）。

能力不是「猜系统支持什么」，而是底座自己登记：
- contract：已冻结的数据契约；
- session：会话门面；
- channel：四类原生通道；
- action：语义动作（由领域插件/内置动作注册）；
- service：产物目录等基础服务。
未验证的字段/能力必须显式标记 experimental / unsupported，不能静默忽略。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .version import BASE_VERSION, CAPABILITIES_SCHEMA


VALID_KINDS = ("contract", "session", "channel", "action", "service")
VALID_STATUS = ("stable", "experimental", "unsupported")


@dataclass
class Capability:
    name: str
    kind: str
    description: str = ""
    version: str = BASE_VERSION
    status: str = "stable"
    tags: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    returns: str = ""
    prerequisites: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in VALID_KINDS:
            raise ValueError(f"非法 capability kind: {self.kind!r}")
        if self.status not in VALID_STATUS:
            raise ValueError(f"非法 capability status: {self.status!r}")
        self.tags = list(self.tags or [])
        self.params = dict(self.params or {})
        self.prerequisites = list(self.prerequisites or [])
        self.detail = dict(self.detail or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "version": self.version,
            "status": self.status,
            "tags": list(self.tags),
            "params": self.params,
            "returns": self.returns,
            "prerequisites": list(self.prerequisites),
            "detail": self.detail,
        }


class CapabilityRegistry:
    def __init__(self, *, owner: str = "mwce_base", version: str = BASE_VERSION) -> None:
        self.owner = owner
        self.version = version
        self._items: dict[str, Capability] = {}

    def register(self, cap: Capability, *, replace: bool = False) -> Capability:
        key = f"{cap.kind}:{cap.name}"
        if key in self._items and not replace:
            raise ValueError(f"能力已存在: {key}（需要覆盖请传 replace=True）")
        self._items[key] = cap
        return cap

    def register_many(self, items: list[Capability], *, replace: bool = False) -> None:
        for cap in items:
            self.register(cap, replace=replace)

    def unregister(self, kind: str, name: str) -> bool:
        return self._items.pop(f"{kind}:{name}", None) is not None

    def get(self, kind: str, name: str) -> Capability | None:
        return self._items.get(f"{kind}:{name}")

    def list(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        tag: str | None = None,
    ) -> list[Capability]:
        items = list(self._items.values())
        if kind:
            items = [c for c in items if c.kind == kind]
        if status:
            items = [c for c in items if c.status == status]
        if tag:
            items = [c for c in items if tag in c.tags]
        return sorted(items, key=lambda c: (VALID_KINDS.index(c.kind), c.name))

    def manifest(self, *, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": CAPABILITIES_SCHEMA,
            "owner": self.owner,
            "version": self.version,
            "counts": {
                kind: sum(1 for c in self._items.values() if c.kind == kind) for kind in VALID_KINDS
            },
            "capabilities": [c.to_dict() for c in self.list()],
        }
        if extra:
            out.update(extra)
        return out


def base_registry() -> CapabilityRegistry:
    """底座 v0 的静态能力清单（动作由 ActionExecutor 再注册进来）。"""
    reg = CapabilityRegistry(owner="mwce_base", version=BASE_VERSION)
    reg.register_many(
        [
            Capability(
                name="result",
                kind="contract",
                description="统一 Result 信封：ok/action/data/error/artifacts/session/timings",
                tags=["frozen", "envelope"],
                detail={"schema": "mwce.result.v1", "fields": ["schema", "ok", "action", "data", "error", "artifacts", "session", "timings"]},
            ),
            Capability(
                name="observation",
                kind="contract",
                description="Observation/GameState/CursorMode/CursorPolicy/Coordinate 冻结契约",
                tags=["frozen", "state"],
                detail={"states": 13, "coordinate_spaces": ["world", "local", "design", "screen"]},
            ),
            Capability(
                name="action",
                kind="contract",
                description="动作契约：语义名、参数、前置/后置条件、幂等、重试、超时、回滚、dry-run、安全等级",
                tags=["frozen", "action"],
                detail={"version": "1"},
            ),
            Capability(
                name="capability_registry",
                kind="contract",
                description="能力注册表：领域插件显式登记自己提供的能力与 experimental/unsupported 状态",
                tags=["frozen", "registry"],
                detail={"schema": CAPABILITIES_SCHEMA},
            ),
            Capability(
                name="game_session",
                kind="session",
                description="GameSession 门面：会话信息、Observation、四类通道懒加载、产物目录",
                tags=["session"],
                prerequisites=["mwctl for observe/input/snap", "mwrc for lua/world"],
            ),
            Capability(
                name="lua",
                kind="channel",
                description="Lua 通道：global/UGC exec_lua + MCP raw 逃生口",
                tags=["mwrc", "escape_hatch"],
                prerequisites=["mwrc 已注入游戏"],
                detail={"adapters": ["BridgeLuaChannel", "MCPLuaChannel"]},
            ),
            Capability(
                name="world",
                kind="channel",
                description="世界方块通道：global CurWorld 读/守卫写/回读校验（数字 id）",
                tags=["world", "mwrc"],
                prerequisites=["已进入世界", "mwrc 已注入"],
                detail={"adapters": ["LuaWorldChannel"], "write_method": "setBlockAll", "string_prefab": "unsupported_in_base_v0"},
            ),
            Capability(
                name="input",
                kind="channel",
                description="桌面输入通道：mwctl state/click/relmove/key/ensure-play；保留 raw run 逃生口",
                tags=["mwctl", "input", "escape_hatch"],
                prerequisites=["mwctl 可用", "游戏窗口存在"],
                detail={"adapters": ["MwctlInputChannel"]},
            ),
            Capability(
                name="snap",
                kind="channel",
                description="截图通道：mwctl snap --json",
                tags=["mwctl", "artifact"],
                prerequisites=["mwctl 可用", "游戏窗口存在"],
                detail={"adapters": ["MwctlSnapChannel"]},
            ),
            Capability(
                name="testbed",
                kind="service",
                description="Testbed/Artifacts：每次运行的 run.json/events.jsonl/artifacts/result.json",
                tags=["artifact", "testbed"],
                detail={"default_root": "modgen/logs/testbed", "env_override": "MWCE_TESTBED_DIR"},
            ),
        ]
    )
    return reg
