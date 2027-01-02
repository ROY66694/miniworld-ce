"""测试环境方块引用与解析。

规则（来自设计）：
- 默认平台/墙/顶都用岩石 ``stone``（已知 id=104，来自仓库实测记录）；
- ``bedrock``/``基岩`` 仅作特殊防火防爆材质，并标记 ``spawn_egg_placeable=False``；
- 支持别名、数字 id、prefab 字符串；未知别名/UUID 在解析时报 ``block_unresolved``，
  不猜 id，由调用方注入 ``BlockResolver``（后续可接 legacy world 解析层）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import TestEnvError


# 仓库实测记录：基础石头（岩石）是 104；旧测试工位用 grass(100)/brown(101)
KNOWN_ALIASES = {
    "stone": 104,
    "rock": 104,
    "岩石": 104,
    "石头": 104,
    "grass": 100,
    "草块": 100,
    "brown": 101,
    "土块": 101,
    "glass": 632,
    "glass_block": 632,
    "透明玻璃": 632,
    "透明玻璃块": 632,
    "air": 0,
    "空气": 0,
}
BEDROCK_ALIASES = {"bedrock", "基岩"}


def normalize_block_ref(ref: Any) -> int | str:
    """规范方块引用：别名归一到英文 canonical，数字保持 int，其它字符串原样保留。"""
    if isinstance(ref, bool):
        raise TestEnvError("invalid_param", "block 不能是布尔值", hint="用 stone / bedrock / 数字 id / prefab 名")
    if isinstance(ref, int):
        if ref < 0:
            raise TestEnvError("invalid_param", f"方块 id 不能为负: {ref}")
        return ref
    if isinstance(ref, str):
        s = ref.strip()
        if not s:
            raise TestEnvError("invalid_param", "block 不能为空")
        low = s.lower()
        if s in KNOWN_ALIASES:
            return _canonical_alias(s)
        if low in KNOWN_ALIASES:
            return _canonical_alias(low)
        if s in BEDROCK_ALIASES or low in BEDROCK_ALIASES:
            return "bedrock"
        if s.lstrip("-").isdigit():
            n = int(s)
            if n < 0:
                raise TestEnvError("invalid_param", f"方块 id 不能为负: {s}")
            return n
        return s
    raise TestEnvError("invalid_type", f"方块引用必须是字符串或整数，收到 {type(ref).__name__}")


def _canonical_alias(alias: str) -> str:
    if alias in BEDROCK_ALIASES or alias.lower() in BEDROCK_ALIASES:
        return "bedrock"
    idv = KNOWN_ALIASES[alias]
    if alias.lower() in ("stone", "rock") or alias in ("岩石", "石头"):
        return "stone"
    if alias in ("grass", "草块"):
        return "grass"
    if alias in ("brown", "土块"):
        return "brown"
    if alias.lower() in ("glass", "glass_block") or alias in ("透明玻璃", "透明玻璃块"):
        return "glass"
    return "air"


@dataclass(frozen=True)
class BlockDef:
    id: int
    name: str = ""
    spawn_egg_placeable: bool = True
    fireproof: bool = False
    blastproof: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": int(self.id),
            "name": self.name,
            "spawn_egg_placeable": bool(self.spawn_egg_placeable),
            "fireproof": bool(self.fireproof),
            "blastproof": bool(self.blastproof),
        }


def stone_def() -> BlockDef:
    return BlockDef(id=104, name="stone")


def air_def() -> BlockDef:
    return BlockDef(id=0, name="air")


def glass_def() -> BlockDef:
    return BlockDef(id=632, name="glass")


def bedrock_def(block_id: int) -> BlockDef:
    return BlockDef(
        id=int(block_id),
        name="bedrock",
        spawn_egg_placeable=False,
        fireproof=True,
        blastproof=True,
    )


class BlockResolver:
    """方块引用 -> BlockDef；领域层通过它隔离真实世界方块表。"""

    def resolve(self, ref: Any) -> BlockDef:  # pragma: no cover - interface
        raise NotImplementedError


class DefaultBlockResolver(BlockResolver):
    """最小默认解析器：已知基础别名 + 显式注入的 bedrock_id/额外映射。

    默认不猜 bedrock 的数值 id；不传 ``bedrock_id`` 时声明 bedrock 会报
    ``block_unresolved``，并提示先真机确认或用 world 解析层注册。
    """

    def __init__(
        self,
        *,
        aliases: dict[str, int] | None = None,
        defs: dict[Any, BlockDef] | None = None,
        bedrock_id: int | None = None,
    ) -> None:
        self._aliases: dict[str, int] = dict(KNOWN_ALIASES)
        if aliases:
            for k, v in aliases.items():
                self._aliases[str(k).strip().lower()] = int(v)
        self._defs: dict[Any, BlockDef] = dict(defs or {})
        self._bedrock_id: int | None = int(bedrock_id) if bedrock_id is not None else None
        if self._bedrock_id is not None:
            self._defs["bedrock"] = bedrock_def(self._bedrock_id)
            self._defs[self._bedrock_id] = bedrock_def(self._bedrock_id)

    def register_alias(self, name: str, block_id: int, **flags: Any) -> None:
        key = str(name).strip().lower()
        self._aliases[key] = int(block_id)
        if flags:
            self._defs[key] = BlockDef(id=int(block_id), name=key, **flags)

    def register_def(self, ref: Any, block: BlockDef) -> None:
        self._defs[ref if not isinstance(ref, str) else ref.strip().lower()] = block

    def resolve(self, ref: Any) -> BlockDef:
        if isinstance(ref, BlockDef):
            return ref
        norm = normalize_block_ref(ref)
        if isinstance(norm, int):
            if norm in self._defs:
                return self._defs[norm]
            return BlockDef(id=norm, name=str(norm))
        low = norm.lower()
        if norm in self._defs:
            return self._defs[norm]
        if low in self._defs:
            return self._defs[low]
        if low in BEDROCK_ALIASES:
            if self._bedrock_id is None:
                raise TestEnvError(
                    "block_unresolved",
                    "bedrock（基岩）数值 id 尚未确认，默认解析器拒绝猜测",
                    hint="真机确认基岩 id 或 prefab 后传入 bedrock_id/自定义 BlockResolver；当前可先把材质改为 stone",
                    detail={"ref": ref, "reason": "bedrock_id_missing"},
                )
            return bedrock_def(self._bedrock_id)
        if low in self._aliases:
            bid = self._aliases[low]
            name = low
            if name in ("岩石", "石头"):
                name = "stone"
            if name in self._defs:
                return self._defs[name]
            return BlockDef(id=bid, name=name)
        raise TestEnvError(
            "block_unresolved",
            f"无法解析方块引用: {ref!r}",
            hint="用已知别名 stone/bedrock/数字 id，或接入 world prefab 解析层注册该名称/UUID",
            detail={"ref": ref},
        )
