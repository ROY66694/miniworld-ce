"""MWCE 测试环境（积木式）核心包。

当前 v0 范围：EnvSpec 解析/校验、局部坐标系、方块解析、玩家/对象站位、
建造/清场计划生成、实例/快照/预设存储；运行时执行后续接上。
"""
from __future__ import annotations

from .blocks import (
    BEDROCK_ALIASES,
    KNOWN_ALIASES,
    BlockDef,
    BlockResolver,
    DefaultBlockResolver,
    air_def,
    bedrock_def,
    glass_def,
    normalize_block_ref,
    stone_def,
)
from .mobs import KNOWN_MOBS, MobDef, normalize_mob_ref, resolve_mob
from .backend import GameSessionBackend, extract_ugc_text
from .errors import TestEnvError
from .frame import InnerSize, LocalFrame
from .runtime import EnvRuntime, allocate_origin
from .planner import (
    BlockOp,
    EnvPlan,
    PlacedEntity,
    PlacedObject,
    PlacedPart,
    clear_plan_for_origin,
    plan_env,
)
from .spec import (
    EnclosureSpec,
    EntityConfineSpec,
    EntitySpec,
    EnvActionSpec,
    EnvSpec,
    LightingSpec,
    MaterialsSpec,
    ObjectSpec,
    PartSpec,
    PlayerSpec,
    ProtectionSpec,
    SpawnEggPadSpec,
    TimeSpec,
    ValidationReport,
)
from .store import (
    PRESET_FIELDS,
    EnvStore,
    default_testenv_dir,
)
from .version import (
    INSTANCE_SCHEMA,
    PRESET_SCHEMA,
    STORE_SCHEMA,
    TESTENV_VERSION,
)

__all__ = [
    "TESTENV_VERSION",
    "STORE_SCHEMA",
    "INSTANCE_SCHEMA",
    "PRESET_SCHEMA",
    "PRESET_FIELDS",
    "KNOWN_ALIASES",
    "BEDROCK_ALIASES",
    "KNOWN_MOBS",
    "MobDef",
    "resolve_mob",
    "normalize_mob_ref",
    "glass_def",
    "EntitySpec",
    "EntityConfineSpec",
    "PlacedEntity",
    "BlockDef",
    "BlockResolver",
    "DefaultBlockResolver",
    "normalize_block_ref",
    "stone_def",
    "air_def",
    "bedrock_def",
    "TestEnvError",
    "InnerSize",
    "LocalFrame",
    "EnclosureSpec",
    "MaterialsSpec",
    "ProtectionSpec",
    "LightingSpec",
    "TimeSpec",
    "PlayerSpec",
    "PartSpec",
    "ObjectSpec",
    "EnvActionSpec",
    "SpawnEggPadSpec",
    "ValidationReport",
    "EnvSpec",
    "BlockOp",
    "PlacedPart",
    "PlacedObject",
    "EnvPlan",
    "plan_env",
    "clear_plan_for_origin",
    "EnvStore",
    "default_testenv_dir",
    "GameSessionBackend",
    "extract_ugc_text",
    "EnvRuntime",
    "allocate_origin",
]
