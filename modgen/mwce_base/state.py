"""MWCE 底座 v0：状态、坐标、光标策略与观测对象。

状态枚举与 scripts/mwctl.py 的 ``STATE_DESC`` 保持一致，避免底座与桌面识别层
出现两套叫法。坐标对象用 ``space`` 显式区分世界坐标与测试环境局部坐标；
测试环境内部默认只暴露局部坐标，由领域层负责映射到世界坐标。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class GameState(str, Enum):
    MAIN_MENU = "main_menu"
    WORLD_LIST = "world_list"
    LOADING = "loading"
    CONFIRM = "confirm"
    DEBUG = "debug"
    PAUSE = "pause"
    MENU = "menu"
    EDITOR = "editor"
    WORLD = "world"
    WORLD_CAPTURED = "world_captured"
    PLAY = "play"
    PLAY_CURSOR = "play_cursor"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: Any) -> "GameState":
        if isinstance(value, cls):
            return value
        text = str(value or "").strip().lower()
        for item in cls:
            if item.value == text or item.name.lower() == text:
                return item
        return cls.UNKNOWN


class CursorMode(str, Enum):
    CAPTURED = "captured"
    FREE = "free"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: Any) -> "CursorMode":
        if isinstance(value, cls):
            return value
        if isinstance(value, bool):
            return cls.CAPTURED if value else cls.FREE
        text = str(value or "").strip().lower()
        if text in ("captured", "true", "1", "yes", "crosshair"):
            return cls.CAPTURED
        if text in ("free", "false", "0", "no", "cursor"):
            return cls.FREE
        return cls.UNKNOWN


class CursorPolicy(str, Enum):
    """动作对光标形态的要求。"""

    CROSSHAIR = "crosshair"  # 需要准星捕获态（如世界内瞄准/点击方块）
    CURSOR = "cursor"  # 需要可见光标（如 UI 点击）
    ANY = "any"

    def allows(self, cursor: CursorMode | bool | str) -> bool:
        mode = CursorMode.from_value(cursor)
        if self is CursorPolicy.ANY:
            return True
        if self is CursorPolicy.CROSSHAIR:
            return mode is CursorMode.CAPTURED
        return mode is CursorMode.FREE


@dataclass(frozen=True)
class Coordinate:
    """三维坐标；``space`` 取值 world / local / design / screen（由使用方约定）。"""

    x: float
    y: float
    z: float
    space: str = "world"

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", float(self.x))
        object.__setattr__(self, "y", float(self.y))
        object.__setattr__(self, "z", float(self.z))
        object.__setattr__(self, "space", str(self.space or "world"))

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def to_list(self) -> list[float]:
        return [self.x, self.y, self.z]

    def int_tuple(self) -> tuple[int, int, int]:
        return (int(round(self.x)), int(round(self.y)), int(round(self.z)))

    def translate(self, dx: float = 0, dy: float = 0, dz: float = 0, *, space: str | None = None) -> "Coordinate":
        return Coordinate(
            self.x + float(dx),
            self.y + float(dy),
            self.z + float(dz),
            space=space or self.space,
        )

    def to_dict(self) -> dict[str, Any]:
        return {"x": self.x, "y": self.y, "z": self.z, "space": self.space}

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Coordinate":
        return cls(
            x=float(value.get("x", 0)),
            y=float(value.get("y", 0)),
            z=float(value.get("z", 0)),
            space=str(value.get("space", "world") or "world"),
        )

    @classmethod
    def from_any(cls, value: Any, *, space: str = "world") -> "Coordinate":
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            merged = dict(value)
            merged.setdefault("space", space)
            return cls.from_dict(merged)
        if isinstance(value, (list, tuple)) and len(value) >= 3:
            return cls(float(value[0]), float(value[1]), float(value[2]), space=space)
        raise ValueError("坐标必须是 Coordinate、dict 或长度>=3 的数组")


@dataclass
class Observation:
    """一次状态观测结果；raw/evidence 保留原生输出便于排查。"""

    state: GameState = GameState.UNKNOWN
    cursor: CursorMode = CursorMode.UNKNOWN
    player: Coordinate | None = None
    aim: Coordinate | None = None
    session: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def captured(self) -> bool | None:
        if self.cursor is CursorMode.UNKNOWN:
            return None
        return self.cursor is CursorMode.CAPTURED

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "cursor": self.cursor.value,
            "captured": self.captured,
            "player": self.player.to_dict() if self.player else None,
            "aim": self.aim.to_dict() if self.aim else None,
            "session": self.session,
            "evidence": self.evidence,
            "raw": self.raw,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Observation":
        player = value.get("player")
        aim = value.get("aim")
        cursor = value.get("cursor")
        if cursor in (None, "") and value.get("captured") is not None:
            cursor = value.get("captured")
        return cls(
            state=GameState.from_value(value.get("state")),
            cursor=CursorMode.from_value(cursor),
            player=Coordinate.from_any(player) if player is not None else None,
            aim=Coordinate.from_any(aim) if aim is not None else None,
            session=dict(value.get("session") or {}),
            evidence=dict(value.get("evidence") or {}),
            raw=dict(value.get("raw") or {}),
        )
