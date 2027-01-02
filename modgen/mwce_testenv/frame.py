"""测试环境局部坐标系。

约定（v0）：
- ``inner.x`` / ``inner.z`` 是内部可走地板格数，内部局部 x∈[0,x-1]、z∈[0,z-1]；
- ``inner.y`` 是地板以上的空气层数，内部空气 y∈[1,inner.y]；
- 局部 y=0 是地板层（实心），y=inner.y+1 是封顶层；
- 地板/封顶覆盖完整外包矩形；封边在四周围 y=1..inner.y；
- 外包盒局部范围：x∈[-1,inner.x]、y∈[0,inner.y+1]、z∈[-1,inner.z]；
- 世界坐标 = origin + 局部坐标；origin 是局部 (0,0,0) 地板格的世界坐标。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

from mwce_base import Coordinate

from .errors import TestEnvError


@dataclass(frozen=True)
class InnerSize:
    x: int
    y: int
    z: int

    def __post_init__(self) -> None:
        for name in ("x", "y", "z"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int):
                raise TestEnvError("invalid_type", f"inner.{name} 必须是整数，收到 {v!r}")
            if v < 1:
                raise TestEnvError("invalid_param", f"inner.{name} 必须 >= 1，收到 {v}")
        if self.x > 64 or self.y > 64 or self.z > 64:
            raise TestEnvError("too_large", "inner 单边暂限 <= 64（v0 保护上限，真机性能上限待验证）")
        if self.x * self.y * self.z > 32768:
            raise TestEnvError("too_large", "inner 体积暂限 <= 32768 格（v0 保护上限，真机性能上限待验证）")
        if self.y < 2:
            # 不是硬错误？玩家站位必须有两格空气；没有玩家时可以建 1 格高。
            # 保持允许，由站位解析报错并给候选。
            pass

    @classmethod
    def from_any(cls, value: Any) -> "InnerSize":
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            unknown = set(value) - {"x", "y", "z"}
            if unknown:
                raise TestEnvError("unsupported_field", f"inner 含未知字段: {sorted(unknown)}", hint="inner 只接受 x/y/z")
            missing = {"x", "y", "z"} - set(value)
            if missing:
                raise TestEnvError("missing_field", f"inner 缺少字段: {sorted(missing)}", hint="inner 需要 x/y/z 三个正整数")
            vals = {k: value[k] for k in ("x", "y", "z")}
        elif isinstance(value, (list, tuple)) and len(value) == 3:
            vals = {"x": value[0], "y": value[1], "z": value[2]}
        else:
            raise TestEnvError("invalid_type", "inner 必须是 {x,y,z} 或 [x,y,z]")
        cooked: dict[str, int] = {}
        for k, v in vals.items():
            if isinstance(v, bool) or not isinstance(v, int):
                raise TestEnvError("invalid_type", f"inner.{k} 必须是整数，收到 {v!r}")
            cooked[k] = int(v)
        return cls(cooked["x"], cooked["y"], cooked["z"])

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "z": self.z}

    @property
    def volume(self) -> int:
        return self.x * self.y * self.z


class LocalFrame:
    """局部/世界坐标换算与内部边界判断。"""

    def __init__(self, origin: Coordinate, inner: InnerSize) -> None:
        if origin.space != "world":
            raise TestEnvError("invalid_param", f"origin 必须是 world 坐标，收到 space={origin.space!r}")
        self.origin = origin
        self.inner = inner

    def to_world(self, local: Any) -> Coordinate:
        lc = self._as_local(local)
        return Coordinate(
            self.origin.x + lc.x,
            self.origin.y + lc.y,
            self.origin.z + lc.z,
            space="world",
        )

    def to_local(self, world: Any) -> Coordinate:
        wc = Coordinate.from_any(world)
        if wc.space != "world":
            raise TestEnvError("invalid_param", f"to_local 需要 world 坐标，收到 space={wc.space!r}")
        return Coordinate(
            wc.x - self.origin.x,
            wc.y - self.origin.y,
            wc.z - self.origin.z,
            space="local",
        )

    @staticmethod
    def _as_local(local: Any) -> Coordinate:
        lc = Coordinate.from_any(local)
        if lc.space not in ("local", "world"):
            # world 传入这里视为已换算过的数值；允许但保留 space
            pass
        return lc

    def in_outer(self, local: Any) -> bool:
        c = self._as_local(local)
        x, y, z = c.int_tuple()
        return (-1 <= x <= self.inner.x) and (0 <= y <= self.inner.y + 1) and (-1 <= z <= self.inner.z)

    def in_interior_air(self, local: Any) -> bool:
        c = self._as_local(local)
        x, y, z = c.int_tuple()
        return (0 <= x <= self.inner.x - 1) and (1 <= y <= self.inner.y) and (0 <= z <= self.inner.z - 1)

    def in_floor(self, local: Any) -> bool:
        c = self._as_local(local)
        x, y, z = c.int_tuple()
        return y == 0 and (-1 <= x <= self.inner.x) and (-1 <= z <= self.inner.z)

    def is_perimeter(self, local: Any) -> bool:
        c = self._as_local(local)
        x, y, z = c.int_tuple()
        return (y >= 1) and (y <= self.inner.y) and (
            x in (-1, self.inner.x) or z in (-1, self.inner.z)
        ) and (-1 <= x <= self.inner.x) and (-1 <= z <= self.inner.z)

    def outer_bounds_local(self) -> dict[str, list[int]]:
        return {
            "min": [-1, 0, -1],
            "max": [self.inner.x, self.inner.y + 1, self.inner.z],
        }

    def outer_bounds_world(self) -> dict[str, list[int]]:
        a = self.to_world((-1, 0, -1)).int_tuple()
        b = self.to_world((self.inner.x, self.inner.y + 1, self.inner.z)).int_tuple()
        return {"min": list(a), "max": list(b)}

    def iter_outer_cells(self) -> Iterator[tuple[int, int, int]]:
        for y in range(0, self.inner.y + 2):
            for z in range(-1, self.inner.z + 1):
                for x in range(-1, self.inner.x + 1):
                    yield (x, y, z)

    def anchors(self) -> dict[str, tuple[int, int, int]]:
        xmax = self.inner.x - 1
        zmax = self.inner.z - 1
        return {
            "center": (self.inner.x // 2, 1, self.inner.z // 2),
            "corner:x0_z0": (0, 1, 0),
            "corner:x0_zmax": (0, 1, zmax),
            "corner:xmax_z0": (xmax, 1, 0),
            "corner:xmax_zmax": (xmax, 1, zmax),
        }

    def anchor(self, name: str) -> tuple[int, int, int]:
        anchors = self.anchors()
        if name not in anchors:
            raise TestEnvError(
                "unknown_anchor",
                f"未知站位锚点: {name!r}",
                hint=f"内置锚点: {', '.join(sorted(anchors))}；或直接给局部格坐标 [x,y,z]",
                detail={"anchor": name, "builtin": sorted(anchors)},
            )
        return anchors[name]

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": self.origin.to_dict(),
            "inner": self.inner.to_dict(),
            "outer_local": self.outer_bounds_local(),
            "outer_world": self.outer_bounds_world(),
            "anchors_local": {k: list(v) for k, v in self.anchors().items()},
        }
