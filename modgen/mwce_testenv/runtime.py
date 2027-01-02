"""测试环境运行时编排：env new / env end / env delete / env use。

设计约束：
- 建环境成功即 active；动作/断言失败不会自动结束（由调用方决定是否 env end）；
- env end 才把玩家送回原位、还原基线全局状态，并按 cleanup 策略清场或冻结为 kept 快照；
- env delete 强制删除 active/kept 实例并清场；删 kept 时不动玩家位置、不改当前全局状态；
- 同名多版本引用必须明确版本（store.resolve 负责报 ambiguous_instance）；
- 所有写方块都逐格回读校验；建环境失败会尝试回滚，回滚不完整会保留实例记录供后续清理；
- 多个保留环境由 allocate_origin 分配不重叠的外包盒（同世界记录参与避让）。
"""
from __future__ import annotations

import copy
import math
import time
from typing import Any

from mwce_base import Coordinate
from mwce_base.channels import ChannelError

from .blocks import BlockResolver, DefaultBlockResolver
from .errors import TestEnvError
from .frame import InnerSize
from .planner import EnvPlan, plan_env
from .spec import EnvSpec
from .store import EnvStore
from .version import TESTENV_VERSION


def _time_text(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts if ts is not None else time.time()))


def _creature_spawn_pos(world: Any) -> list[float | int]:
    """实体坐标是方块最小角；生成时取方块中心 (x+0.5, y, z+0.5)，避免贴墙/围笼时碰撞体积压进相邻方块。"""
    vals = list(world)[:3]
    x, y, z = vals[0], vals[1], vals[2]
    return [round(float(x) + 0.5, 4), y, round(float(z) + 0.5, 4)]


def _box_from_record(rec: dict[str, Any]) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
    ow = rec.get("outer_world")
    if isinstance(ow, dict) and isinstance(ow.get("min"), (list, tuple)) and isinstance(ow.get("max"), (list, tuple)):
        try:
            return tuple(int(x) for x in ow["min"][:3]), tuple(int(x) for x in ow["max"][:3])  # type: ignore[return-value]
        except Exception:
            return None
    return None


def _boxes_overlap(a_min: tuple[int, int, int], a_max: tuple[int, int, int],
                   b_min: tuple[int, int, int], b_max: tuple[int, int, int]) -> bool:
    return not (
        a_max[0] < b_min[0] or b_max[0] < a_min[0]
        or a_max[1] < b_min[1] or b_max[1] < a_min[1]
        or a_max[2] < b_min[2] or b_max[2] < a_min[2]
    )


def _record_in_world(rec: dict[str, Any], *, owid: int | None = None, world_id: str | None = None) -> bool:
    """判断已有记录是否可能与目标世界同世界；身份缺失时保守视为同世界。"""
    if owid is not None and rec.get("owid") is not None:
        try:
            if int(rec["owid"]) != int(owid):
                return False
        except Exception:
            pass
    if world_id is not None and rec.get("world_id") is not None:
        if str(rec["world_id"]) != str(world_id):
            return False
    return True


def allocate_origin(
    store: EnvStore,
    inner: InnerSize | dict[str, Any] | list[int] | tuple[int, int, int],
    *,
    owid: int | None = None,
    world_id: str | None = None,
    base: tuple[int, int, int] = (0, 150, 0),
    margin: int = 1,
    max_ring: int = 64,
) -> tuple[int, int, int]:
    """为环境分配不与同世界已有实例外包盒重叠的 origin（world 坐标最小角）。

    origin 约定与 planner 相同：内部地板局部 (0,0,0) 对应 origin；
    外包盒覆盖 x∈[ox-1, ox+inner.x], y∈[oy, oy+inner.y+1], z∈[oz-1, oz+inner.z]。
    """
    inner_obj = inner if isinstance(inner, InnerSize) else InnerSize.from_any(inner)
    if not isinstance(store, EnvStore):
        store = EnvStore()
    existing: list[tuple[tuple[int, int, int], tuple[int, int, int]]] = []
    for rec in store.list_instances():
        if not _record_in_world(rec, owid=owid, world_id=world_id):
            continue
        box = _box_from_record(rec)
        if box is not None:
            existing.append(box)
    step_x = inner_obj.x + 2 + 2 * max(0, int(margin))
    step_z = inner_obj.z + 2 + 2 * max(0, int(margin))
    ox0, oy0, oz0 = (int(base[0]), int(base[1]), int(base[2]))

    def _conflict(ox: int, oz: int) -> bool:
        c_min = (ox - 1, oy0, oz - 1)
        c_max = (ox + inner_obj.x, oy0 + inner_obj.y + 1, oz + inner_obj.z)
        m = max(0, int(margin))
        if m:
            c_min = (c_min[0] - m, c_min[1] - m, c_min[2] - m)
            c_max = (c_max[0] + m, c_max[1] + m, c_max[2] + m)
        return any(_boxes_overlap(c_min, c_max, bmin, bmax) for bmin, bmax in existing)

    def _candidates():
        yield (0, 0)
        for ring in range(1, max_ring + 1):
            ring_cells = []
            for gx in range(-ring, ring + 1):
                for gz in range(-ring, ring + 1):
                    if max(abs(gx), abs(gz)) != ring:
                        continue
                    ring_cells.append((gx, gz))
            # 近中心优先、同距离按固定顺序，保证可复现
            ring_cells.sort(key=lambda g: (abs(g[0]) + abs(g[1]), g[0], g[1]))
            yield from ring_cells

    for gx, gz in _candidates():
        ox = ox0 + gx * step_x
        oz = oz0 + gz * step_z
        if not _conflict(ox, oz):
            return (ox, oy0, oz)
    raise TestEnvError(
        "no_space",
        f"找不到可用的不重叠环境空间（inner={inner_obj.to_dict()}, 已有 {len(existing)} 个环境）",
        hint="清理旧环境或扩大 max_ring / 手工指定 origin",
        detail={"inner": inner_obj.to_dict(), "existing_count": len(existing), "base": list(base)},
    )


class EnvRuntime:
    def __init__(
        self,
        *,
        world: Any = None,
        backend: Any = None,
        store: EnvStore | None = None,
        resolver: BlockResolver | None = None,
        owid: int | None = None,
        world_id: str | None = None,
        action_executor: Any = None,
    ) -> None:
        self.world = world
        self.backend = backend
        self.store = store if store is not None else EnvStore()
        self.resolver = resolver if resolver is not None else DefaultBlockResolver()
        self.owid = int(owid) if owid is not None else None
        self.world_id = str(world_id) if world_id is not None else None
        self.action_executor = action_executor

    # ------------------------------------------------------------------ #
    # 通道辅助
    # ------------------------------------------------------------------ #
    def _require_world(self) -> Any:
        if self.world is None:
            raise TestEnvError("world_unavailable", "未注入 World 通道，无法读写方块", hint="确认游戏会话/mwrc 可用")
        return self.world

    def _require_backend(self) -> Any:
        if self.backend is None:
            raise TestEnvError("backend_unavailable", "未注入测试环境后端，无法操作玩家/全局状态", hint="确认游戏会话/mwrc 可用")
        return self.backend

    @staticmethod
    def _coord(pos: Any) -> Coordinate:
        return Coordinate(int(pos[0]), int(pos[1]), int(pos[2]), space="world")

    async def _read_blocks(self, world: Any, positions: list[Any]) -> list[dict[str, Any]]:
        """优先用 World 通道的批量读（单次 Lua）；没有批量接口则逐格回退。"""
        coords = [self._coord(p) for p in positions]
        batch_fn = getattr(world, "read_blocks", None)
        if callable(batch_fn):
            return await batch_fn(coords)
        out: list[dict[str, Any]] = []
        for coord in coords:
            try:
                blk = await world.read_block(coord)
                if isinstance(blk, dict):
                    out.append({"ok": True, "id": blk.get("id"), "data": blk.get("data", 0)})
                elif blk is None:
                    out.append({"ok": True, "id": None, "data": None})
                else:
                    out.append({"ok": True, "id": blk, "data": 0})
            except Exception as exc:
                out.append({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        return out

    async def _write_blocks(
        self, world: Any, items: list[tuple[Any, int, int]], *, verify: bool = True, stop_on_error: bool = True
    ) -> list[dict[str, Any]]:
        """优先用 World 通道的批量写（单次 Lua）；没有批量接口则逐格回退。"""
        batch_fn = getattr(world, "write_blocks", None)
        if callable(batch_fn):
            return await batch_fn(
                [(self._coord(p), int(bid), int(data)) for p, bid, data in items],
                verify=verify, stop_on_error=stop_on_error,
            )
        out: list[dict[str, Any]] = []
        for pos, bid, data in items:
            coord = self._coord(pos)
            entry: dict[str, Any] = {
                "ok": False, "pos": [int(pos[0]), int(pos[1]), int(pos[2])],
                "before": None, "after": None, "verified": None, "stage": "",
            }
            try:
                before = await world.read_block(coord)
                if isinstance(before, dict):
                    entry["before"] = {"id": int(before.get("id", 0)), "data": int(before.get("data", 0) or 0)}
                res = await world.write_block(coord, int(bid), data=int(data), verify=verify)
                after = res.get("after") if isinstance(res, dict) else None
                if isinstance(after, dict):
                    entry["after"] = {"id": int(after.get("id", 0)), "data": int(after.get("data", 0) or 0)}
                entry["verified"] = bool(res.get("verified")) if isinstance(res, dict) else bool(verify)
                entry["ok"] = True
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
                entry["stage"] = "write"
                out.append(entry)
                if stop_on_error:
                    break
                continue
            out.append(entry)
        return out

    async def _check_area_empty(self, plan: EnvPlan) -> None:
        """建环境前确认外包盒全是空气，避免覆盖/清场时破坏世界原有方块。"""
        world = self._require_world()
        origin = plan.frame.origin
        inner = plan.frame.inner
        ox, oy, oz = int(origin.x), int(origin.y), int(origin.z)
        wmin = (ox - 1, oy, oz - 1)
        wmax = (ox + inner.x, oy + inner.y + 1, oz + inner.z)
        positions = [
            (x, y, z)
            for y in range(wmin[1], wmax[1] + 1)
            for z in range(wmin[2], wmax[2] + 1)
            for x in range(wmin[0], wmax[0] + 1)
        ]
        try:
            results = await self._read_blocks(world, positions)
        except Exception as exc:
            raise TestEnvError(
                "area_check_failed",
                f"检查测试环境目标区域失败: {exc}",
                hint="确认游戏处于已加载的试玩态且 World 通道可用；未写入任何方块",
                detail={"outer_world": {"min": list(wmin), "max": list(wmax)}, "error": str(exc)[:200]},
            ) from exc
        if len(results) != len(positions):
            raise TestEnvError(
                "area_check_failed",
                f"检查测试环境目标区域返回数量异常：期望 {len(positions)} 实际 {len(results)}",
                hint="确认 World 通道批量读取结果完整；未写入任何方块",
                detail={"outer_world": {"min": list(wmin), "max": list(wmax)}},
            )
        checked = 0
        for (x, y, z), res in zip(positions, results):
            checked += 1
            if not isinstance(res, dict) or not res.get("ok") or res.get("id") is None:
                err = res.get("error") if isinstance(res, dict) else f"bad result: {res!r}"
                raise TestEnvError(
                    "area_check_failed",
                    f"检查测试环境目标区域失败（world={[x, y, z]}）: {err}",
                    hint="确认游戏处于已加载的试玩态且 World 通道可用；未写入任何方块",
                    detail={"world": [x, y, z], "checked": checked, "error": str(err)[:200]},
                )
            try:
                bid_int = int(res.get("id") or 0)
            except Exception:
                bid_int = -1
            if bid_int != 0:
                raise TestEnvError(
                    "area_not_empty",
                    f"测试环境目标区域已有方块（world={[x, y, z]}，block_id={bid_int}），拒绝覆盖",
                    hint="换一个 origin，或先清理该区域后重试；未写入任何方块",
                    detail={
                        "world": [x, y, z],
                        "block_id": bid_int,
                        "checked": checked,
                        "outer_world": {"min": list(wmin), "max": list(wmax)},
                    },
                )
        return None

    async def _apply_build_ops(self, plan: EnvPlan) -> dict[str, Any]:
        world = self._require_world()
        items = [(tuple(int(v) for v in op.world), int(op.block.id), 0) for op in plan.build_ops]
        total = len(items)
        if total == 0:
            return {"written": 0, "total": 0}
        try:
            results = await self._write_blocks(world, items, verify=True, stop_on_error=True)
        except Exception as exc:
            # 批量调用整体异常（如超时）：外包盒已预检为空，按全部规划位置写空气兜底回滚
            rollback = await self._rollback_writes([(pos, {"id": 0, "data": 0}) for pos, _, _ in items])
            raise TestEnvError(
                "build_failed",
                f"建环境批量写入方块失败: {exc}",
                hint="已尝试把规划位置回滚为空；若回滚不完整，保留的实例记录会给出残留位置",
                detail={
                    "op_index": 0, "role": None, "world": list(items[0][0]), "block_id": items[0][1],
                    "total_ops": total, "written_before_failure": 0, "rollback": rollback,
                    "error": {"type": type(exc).__name__, "message": str(exc)[:300]},
                },
            ) from exc
        ok_count = 0
        failed_entry: dict[str, Any] | None = None
        failed_index = -1
        written: list[tuple[tuple[int, int, int], dict[str, Any] | None]] = []
        for i, res in enumerate(results):
            if not isinstance(res, dict):
                failed_entry = {"ok": False, "error": f"bad write result: {res!r}", "stage": "write"}
                failed_index = i
                break
            if res.get("ok"):
                ok_count += 1
                before = res.get("before") if isinstance(res.get("before"), dict) else None
                if before is not None:
                    before = {"id": int(before.get("id", 0)), "data": int(before.get("data", 0) or 0)}
                written.append((items[i][0], before))
            else:
                failed_entry = res
                failed_index = i
                break
        if failed_entry is not None or len(results) < total and failed_index < 0:
            if failed_index < 0:
                failed_index = len(results)
                failed_entry = {"ok": False, "error": "批量写入提前结束但没有失败返回", "stage": "write"}
            rollback = await self._rollback_writes(written)
            pos = items[failed_index][0]
            role = plan.build_ops[failed_index].role if failed_index < len(plan.build_ops) else None
            bid = items[failed_index][1]
            err_msg = str(failed_entry.get("error") or "unknown batch write failure")
            err_stage = failed_entry.get("stage") or "write"
            raise TestEnvError(
                "build_failed",
                f"建环境写入方块失败（第 {failed_index + 1}/{total} 个，role={role}，world={list(pos)}）: {err_msg}",
                hint="已尝试回滚本次写入；若回滚不完整，保留的实例记录会给出残留位置",
                detail={
                    "op_index": failed_index,
                    "role": role,
                    "world": list(pos),
                    "block_id": bid,
                    "total_ops": total,
                    "written_before_failure": len(written),
                    "failure_stage": err_stage,
                    "rollback": rollback,
                    "error": {"type": "batch_write_failed", "message": err_msg[:300]},
                },
            )
        return {"written": ok_count, "total": total}

    async def _rollback_writes(self, written: list[tuple[tuple[int, int, int], dict[str, Any] | None]]) -> dict[str, Any]:
        world = self._require_world()
        restored = 0
        skipped_unknown_before = 0
        failed: list[dict[str, Any]] = []
        targets: list[tuple[tuple[int, int, int], int, int]] = []
        for pos, before in reversed(written):
            if before is None:
                skipped_unknown_before += 1
                continue
            targets.append((tuple(pos), int(before.get("id", 0)), int(before.get("data", 0) or 0)))
        if not targets:
            return {"ok": skipped_unknown_before == 0, "restored": 0, "skipped_unknown_before": skipped_unknown_before,
                    "failed": [], "failed_count": 0}
        try:
            results = await self._write_blocks(world, targets, verify=True, stop_on_error=False)
        except Exception as exc:
            return {
                "ok": False, "restored": 0, "skipped_unknown_before": skipped_unknown_before,
                "failed": [{"pos": list(p), "error": str(exc)[:200]} for p, _, _ in targets],
                "failed_count": len(targets),
            }
        for idx, (pos, _bid, _data) in enumerate(targets):
            res = results[idx] if idx < len(results) else {"ok": False, "error": "missing rollback result"}
            if isinstance(res, dict) and res.get("ok"):
                restored += 1
            else:
                err = res.get("error") if isinstance(res, dict) else str(res)
                failed.append({"pos": list(pos), "error": str(err)[:200]})
        return {
            "ok": not failed and skipped_unknown_before == 0,
            "restored": restored,
            "skipped_unknown_before": skipped_unknown_before,
            "failed": failed[:50],
            "failed_count": len(failed),
        }

    async def _apply_clear_ops(self, record: dict[str, Any]) -> dict[str, Any]:
        world = self._require_world()
        box = _box_from_record(record)
        if box is None:
            raise TestEnvError("invalid_record", f"实例 {record.get('id')} 缺少 outer_world 清场范围")
        (x0, y0, z0), (x1, y1, z1) = box
        positions = [
            (x, y, z)
            for y in range(y0, y1 + 1)
            for z in range(z0, z1 + 1)
            for x in range(x0, x1 + 1)
        ]
        total = len(positions)
        cleared = 0
        already_air = 0
        residual: list[dict[str, Any]] = []
        try:
            read_results = await self._read_blocks(world, positions)
        except Exception as exc:
            raise TestEnvError(
                "cleanup_incomplete",
                f"清场读取方块失败: {exc}",
                hint="检查 World 通道后重试 env end / env delete",
                detail={"range": {"min": [x0, y0, z0], "max": [x1, y1, z1]}, "error": str(exc)[:200]},
            ) from exc
        to_clear: list[tuple[tuple[int, int, int], dict[str, Any] | None]] = []
        for pos, rr in zip(positions, read_results):
            if not isinstance(rr, dict) or not rr.get("ok") or rr.get("id") is None:
                err = rr.get("error") if isinstance(rr, dict) else f"bad read result: {rr!r}"
                residual.append({"pos": list(pos), "error": f"read_failed: {str(err)[:180]}"})
                continue
            try:
                bid = int(rr.get("id") or 0)
                bdata = int(rr.get("data", 0) or 0)
            except Exception:
                bid, bdata = -1, -1
            if bid == 0 and bdata == 0:
                already_air += 1
                continue
            to_clear.append((pos, {"id": bid, "data": bdata}))
        if to_clear:
            try:
                write_results = await self._write_blocks(
                    world, [(pos, 0, 0) for pos, _cur in to_clear], verify=True, stop_on_error=False
                )
            except Exception as exc:
                for pos, cur in to_clear:
                    residual.append({"pos": list(pos), "error": f"write_failed: {str(exc)[:200]}", "current": cur})
            else:
                for idx, (pos, cur) in enumerate(to_clear):
                    wr = write_results[idx] if idx < len(write_results) else {"ok": False, "error": "missing clear result"}
                    if isinstance(wr, dict) and wr.get("ok"):
                        cleared += 1
                    else:
                        err = wr.get("error") if isinstance(wr, dict) else str(wr)
                        after = wr.get("after") if isinstance(wr, dict) else None
                        residual.append({
                            "pos": list(pos),
                            "error": str(err or "clear write failed")[:200],
                            "current": after if isinstance(after, dict) else cur,
                        })
        if residual:
            raise TestEnvError(
                "cleanup_incomplete",
                f"清场未完成：外包盒内还有 {len(residual)} 格未清成空气（清掉 {cleared} 格，原本空气 {already_air} 格）",
                hint="检查残留坐标；环境记录已保留，可修复后重试 env end / env delete",
                detail={
                    "residual_count": len(residual),
                    "residual": residual[:100],
                    "range": {"min": [x0, y0, z0], "max": [x1, y1, z1]},
                    "total": total,
                    "cleared": cleared,
                    "already_air": already_air,
                },
            )
        return {
            "cleared": cleared,
            "already_air": already_air,
            "total": total,
            "verified": True,
            "range": {"min": [x0, y0, z0], "max": [x1, y1, z1]},
        }

    async def _repair_record(self, record: dict[str, Any]) -> dict[str, Any]:
        world = self._require_world()
        expected: dict[tuple[int, int, int], int] = {}
        for b in record.get("blocks") or []:
            if b.get("op") != "set" or not b.get("world"):
                continue
            try:
                expected[tuple(int(v) for v in b["world"][:3])] = int(b["block_id"])
            except Exception:
                continue
        warnings: list[str] = []
        for o in record.get("objects") or []:
            if o.get("status") == "placed_manual":
                for p in o.get("parts") or []:
                    try:
                        expected[tuple(int(v) for v in p["world"][:3])] = int(p["block"]["id"])
                    except Exception:
                        continue
            elif o.get("status") == "pending_manual":
                warnings.append(f"对象 {o.get('name')} 是 pending_manual，没有方块清单，无法校验/重建")
        positions = list(expected.keys())
        checked = len(positions)
        ok = 0
        repaired: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        if not positions:
            return {"checked": 0, "ok": 0, "repaired_count": 0, "repaired": [], "warnings": warnings}
        try:
            read_results = await self._read_blocks(world, positions)
        except Exception as exc:
            raise TestEnvError(
                "repair_failed",
                f"按快照读取方块失败: {exc}",
                hint="检查世界方块读取通道后重试 env use",
                detail={"checked": checked, "error": str(exc)[:200]},
            ) from exc
        pending: list[tuple[tuple[int, int, int], int, int | None]] = []
        for pos, rr in zip(positions, read_results):
            bid = expected[pos]
            cur_id: int | None = None
            if not isinstance(rr, dict) or not rr.get("ok") or rr.get("id") is None:
                err = rr.get("error") if isinstance(rr, dict) else f"bad read result: {rr!r}"
                warnings.append(f"读取方块失败 world={list(pos)}: {str(err)[:120]}")
            else:
                try:
                    cur_id = int(rr.get("id"))
                except Exception:
                    cur_id = None
            if cur_id == bid:
                ok += 1
                continue
            pending.append((pos, bid, cur_id))
        if pending:
            try:
                write_results = await self._write_blocks(
                    world, [(pos, bid, 0) for pos, bid, _cur in pending], verify=True, stop_on_error=False
                )
            except Exception as exc:
                for pos, bid, _cur in pending:
                    failed.append({"world": list(pos), "to": int(bid), "error": str(exc)[:200]})
            else:
                for idx, (pos, bid, cur_id) in enumerate(pending):
                    wr = write_results[idx] if idx < len(write_results) else {"ok": False, "error": "missing repair result"}
                    if isinstance(wr, dict) and wr.get("ok"):
                        repaired.append({"world": list(pos), "from": cur_id, "to": int(bid)})
                    else:
                        err = wr.get("error") if isinstance(wr, dict) else str(wr)
                        failed.append({"world": list(pos), "to": int(bid), "error": str(err or "repair write failed")[:200]})
        if failed:
            raise TestEnvError(
                "repair_failed",
                f"按快照重建/补修方块失败：{len(failed)} 格未写入",
                hint="检查世界方块写入通道后重试 env use",
                detail={"checked": checked, "repaired_count": len(repaired), "failed": failed[:50], "failed_count": len(failed)},
            )
        return {
            "checked": checked,
            "ok": ok,
            "repaired_count": len(repaired),
            "repaired": repaired,
            "warnings": warnings,
        }

    async def _teleport(self, pos: Any) -> dict[str, Any]:
        be = self._require_backend()
        if not isinstance(pos, (list, tuple)) or len(pos) < 3:
            raise TestEnvError("invalid_param", f"传送目标坐标非法: {pos!r}")
        if not hasattr(be, "teleport_player"):
            raise TestEnvError("backend_unsupported", "当前后端不支持传送玩家")
        try:
            res = await be.teleport_player(list(pos[:3]))
        except TestEnvError:
            raise
        except Exception as exc:
            raise TestEnvError("teleport_failed", f"传送玩家异常: {type(exc).__name__}: {str(exc)[:240]}") from exc
        if not isinstance(res, dict):
            res = {"ok": bool(res)}
        if not res.get("ok"):
            raise TestEnvError(
                "teleport_failed",
                f"传送玩家到 {list(pos[:3])} 失败: {res.get('detail') or res.get('error') or 'unknown'}",
                detail=res,
            )
        return res

    async def _spawn_entities(self, record: dict[str, Any], plan: EnvPlan) -> tuple[dict[str, Any], dict[str, Any]]:
        """按计划生成生物；即使部分失败也会把已生成的 objid 写回 runtime 供回滚清理。"""
        ents = list(getattr(plan, "entities", []) or [])
        runtime = dict(record.get("runtime") or {})
        doc: dict[str, Any] = {
            "status": "noop", "items": [], "spawned_objids": [], "warnings": [],
        }
        if not ents:
            runtime["entities"] = doc
            record["runtime"] = runtime
            return record, doc
        be = self._require_backend()
        if not hasattr(be, "spawn_creature"):
            raise TestEnvError(
                "backend_unsupported",
                "当前后端不支持 spawn_creature，无法生成生物",
                hint="更新运行时后端后重试",
            )
        items: list[dict[str, Any]] = []
        spawned_objids: list[int] = []
        warnings: list[str] = []
        failed_at = ""
        for ent in ents:
            item: dict[str, Any] = {
                "name": ent.name,
                "mob": ent.mob_ref,
                "mob_id": int(ent.mob_id),
                "count": int(ent.count),
                "requested_world": list(ent.world),
                "status": "pending",
                "objids": [],
                "positions": [],
                "alive": [],
            }
            try:
                res = await be.spawn_creature(_creature_spawn_pos(ent.world), int(ent.mob_id), int(ent.count))
            except Exception as exc:
                detail = exc.detail if isinstance(exc, TestEnvError) else {"error": str(exc)[:240]}
                item["status"] = "failed"
                item["error"] = exc.message if isinstance(exc, TestEnvError) else f"{type(exc).__name__}: {str(exc)[:240]}"
                item["detail"] = detail
                items.append(item)
                failed_at = ent.name
                break
            objids = [int(x) for x in (res or {}).get("objids") or []]
            if isinstance(res, dict) and res.get("ok") and objids:
                item.update({
                    "status": "spawned",
                    "objids": objids,
                    "positions": res.get("positions") or [],
                    "alive": res.get("alive") or [],
                })
                items.append(item)
                for oid in objids:
                    if oid not in spawned_objids:
                        spawned_objids.append(oid)
                if len(objids) < int(ent.count):
                    warnings.append(f"生物 {ent.name} 请求 {ent.count} 只，实际返回 {len(objids)} 个 objid")
            else:
                item["status"] = "failed"
                item["error"] = (res or {}).get("raw") or "SpawnCreature 未返回 objid"
                items.append(item)
                failed_at = ent.name
                break
        spawned_any = bool(spawned_objids)
        all_ok = len(items) == len(ents) and all(i.get("status") == "spawned" for i in items)
        doc.update({
            "status": "applied" if all_ok else ("partial" if spawned_any else "failed"),
            "items": items,
            "spawned_objids": spawned_objids,
            "warnings": warnings,
        })
        runtime["entities"] = doc
        record["runtime"] = runtime
        try:
            record = self.store.update_instance(record)
        except Exception as exc:
            warnings.append(f"更新生物生成记录异常: {str(exc)[:160]}")
        if not all_ok:
            bad = next((i for i in items if i.get("status") != "spawned"), {})
            raise TestEnvError(
                "entity_spawn_failed",
                f"生物 {bad.get('name') or failed_at or '?'} 生成失败: {bad.get('error') or 'SpawnCreature 未返回 objid'}",
                hint="确认游戏处于试玩态、生物 id 与坐标合法；已生成的生物会随回滚一起移除",
                detail={"entity": bad.get("name"), "mob_id": bad.get("mob_id"), "world": bad.get("requested_world"), "entities": doc},
            )
        return record, doc

    async def _query_area_creatures(self, record: dict[str, Any], warnings: list[str] | None = None) -> tuple[list[int] | None, dict[str, Any]]:
        """查询环境外包盒当前全部生物 objid；不支持或失败时返回 None + 说明。"""
        be = self.backend
        if be is None or not hasattr(be, "list_creatures_in_area"):
            return None, {"supported": False, "ok": False, "count": None}
        try:
            res = await be.list_creatures_in_area(copy.deepcopy(record.get("outer_world") or {}))
        except TestEnvError as exc:
            if warnings is not None:
                warnings.append(f"环境外包盒生物扫描失败（仅按登记 objid 清理）: {exc.message}")
            return None, {"supported": True, "ok": False, "count": None, "error": exc.to_dict()}
        except Exception as exc:
            if warnings is not None:
                warnings.append(f"环境外包盒生物扫描异常（仅按登记 objid 清理）: {type(exc).__name__}: {str(exc)[:200]}")
            return None, {"supported": True, "ok": False, "count": None, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        if not isinstance(res, dict) or not res.get("ok"):
            if warnings is not None:
                warnings.append("环境外包盒生物扫描未返回有效结果（仅按登记 objid 清理）")
            return None, {"supported": True, "ok": False, "count": None}
        ids: list[int] = []
        for x in res.get("objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in ids:
                ids.append(n)
        return ids, {"supported": True, "ok": True, "count": len(ids)}

    async def _despawn_record_entities(
        self,
        record: dict[str, Any],
        *,
        raise_on_fail: bool = True,
        sweep_area: bool = True,
    ) -> dict[str, Any]:
        """移除本环境生成的生物；默认先扫外包盒补漏，再统一 despawn 并复核残留。

        - tracked_objids：runtime 里登记的 entities / 动作层 objid（即使跑出外包盒也会按 id 移除）
        - discovered_objids：外包盒扫描发现但未登记的“漏网”生物（手动放置、生成记录丢失等）
        - 只有全部确认移除后才会继续清方块，避免生物留在高空随平台消失后掉落
        """
        runtime = dict(record.get("runtime") or {})
        edoc = runtime.get("entities") if isinstance(runtime.get("entities"), dict) else {}
        tracked_ids: list[int] = []

        def _add_tracked(vals: Any) -> None:
            for x in vals or []:
                try:
                    n = int(x)
                except Exception:
                    continue
                if n not in tracked_ids:
                    tracked_ids.append(n)

        _add_tracked(edoc.get("spawned_objids"))
        for item in edoc.get("items") or []:
            if isinstance(item, dict):
                _add_tracked(item.get("objids"))
        # 动作层（spawn_egg）在环境内生成的生物也归本实例清理
        _add_tracked(runtime.get("action_spawned_objids"))
        act_doc = runtime.get("action") if isinstance(runtime.get("action"), dict) else {}
        _add_tracked(act_doc.get("spawned_objids"))

        warnings: list[str] = []
        area_ids: list[int] | None = None
        scan_before: dict[str, Any] = {"supported": False, "ok": False, "count": None}
        if sweep_area:
            area_ids, scan_before = await self._query_area_creatures(record, warnings)
        objids = list(tracked_ids)
        discovered: list[int] = []
        for oid in area_ids or []:
            if oid not in objids:
                objids.append(oid)
                discovered.append(oid)
        if not objids:
            return {
                "status": "noop",
                "requested": 0,
                "items": [],
                "warnings": warnings,
                "tracked_objids": tracked_ids,
                "discovered_objids": [],
                "area_scan": {"before": scan_before, "after": None},
            }

        be = self._require_backend()
        items_by_id: dict[int, dict[str, Any]] = {}

        def _merge_items(items: Any) -> None:
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                try:
                    oid = int(item.get("objid"))
                except Exception:
                    continue
                items_by_id[oid] = dict(item)

        attempted: list[int] = list(objids)
        attempt_ok = True
        if not hasattr(be, "despawn_creatures"):
            attempt_ok = False
            warnings.append("当前后端不支持 despawn_creatures")
        else:
            try:
                res = await be.despawn_creatures(objids)
                attempt_ok = bool((res or {}).get("ok"))
                _merge_items((res or {}).get("items"))
                warnings.extend((res or {}).get("warnings") or [])
            except TestEnvError as exc:
                attempt_ok = False
                warnings.append(exc.message)
            except Exception as exc:
                attempt_ok = False
                warnings.append(f"移除生物异常: {type(exc).__name__}: {str(exc)[:200]}")

        remaining: list[int] | None = None
        scan_after: dict[str, Any] | None = None
        # 若扫描可用，despawn 后再复核一次外包盒；有漏网则补杀一轮，仍残留则判失败不继续清方块
        if sweep_area and scan_before.get("supported") and scan_before.get("ok") and hasattr(be, "despawn_creatures"):
            remaining, scan_after = await self._query_area_creatures(record, warnings)
            if remaining:
                for oid in remaining:
                    if oid not in attempted:
                        attempted.append(oid)
                try:
                    res2 = await be.despawn_creatures(list(remaining))
                    if not bool((res2 or {}).get("ok")):
                        attempt_ok = False
                    _merge_items((res2 or {}).get("items"))
                    warnings.extend((res2 or {}).get("warnings") or [])
                except TestEnvError as exc:
                    attempt_ok = False
                    warnings.append(exc.message)
                except Exception as exc:
                    attempt_ok = False
                    warnings.append(f"补杀残留生物异常: {type(exc).__name__}: {str(exc)[:200]}")
                remaining2, scan_after2 = await self._query_area_creatures(record, warnings)
                if remaining2 is not None:
                    remaining = remaining2
                if scan_after2 is not None:
                    scan_after = scan_after2
                if remaining:
                    attempt_ok = False
                    warnings.append(f"清场前仍检测到环境外包盒内生物未移除: {remaining}")

        items = list(items_by_id.values())
        ok = bool(attempt_ok) and not remaining
        out = {
            "status": "applied" if ok else "failed",
            "requested": len(attempted),
            "items": items,
            "warnings": warnings,
            "tracked_objids": tracked_ids,
            "discovered_objids": discovered,
            "area_scan": {"before": scan_before, "after": scan_after},
        }
        edoc = dict(edoc or {})
        edoc["cleanup"] = out
        runtime["entities"] = edoc
        record["runtime"] = runtime
        if record.get("state") != "kept" and not record.get("immutable"):
            try:
                self.store.update_instance(record)
            except Exception:
                pass
        if not ok and raise_on_fail:
            raise TestEnvError(
                "entity_cleanup_failed",
                f"移除测试环境生成的生物失败（{out['requested']} 个中未全部确认移除）",
                hint="确认游戏在线并重试 env end / env delete；失败时环境保持 active/kept 且不清方块，避免残留生物随平台消失后掉落",
                detail={"entity_cleanup": out, "instance": record.get("id")},
            )
        return out

    async def _creature_alive_map(self, record: dict[str, Any], objids: list[int], warnings: list[str]) -> tuple[dict[int, bool] | None, dict[str, Any]]:
        """回读 tracked objid 是否存活；优先 Debug Actor:IsExist，退路是外包盒范围查询。"""
        ids: list[int] = []
        for x in objids:
            if x not in ids:
                ids.append(x)
        if not ids:
            return {}, {"supported": True, "method": "none", "checked": 0}
        be = self.backend
        if be is not None and hasattr(be, "creature_status"):
            try:
                res = await be.creature_status(ids)
                if isinstance(res, dict) and res.get("ok"):
                    alive_map: dict[int, bool] = {}
                    for item in res.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        try:
                            oid = int(item.get("objid"))
                        except Exception:
                            continue
                        alive_map[oid] = bool(item.get("alive"))
                    for oid in ids:
                        alive_map.setdefault(oid, False)
                    return alive_map, {"supported": True, "method": "creature_status", "checked": len(ids)}
            except TestEnvError as exc:
                warnings.append(f"生物存活回读失败，尝试外包盒范围复核: {exc.message}")
            except Exception as exc:
                warnings.append(f"生物存活回读异常，尝试外包盒范围复核: {type(exc).__name__}: {str(exc)[:160]}")
        area_ids, scan = await self._query_area_creatures(record, warnings)
        if area_ids is not None:
            area_set = set(area_ids)
            return {oid: (oid in area_set) for oid in ids}, {
                "supported": True, "method": "area_scan", "checked": len(ids), "area_count": len(area_ids),
            }
        return None, {"supported": False, "method": "", "checked": 0, "scan": scan}

    async def _sync_record_entities_for_use(self, record: dict[str, Any]) -> dict[str, Any]:
        """env use 时补重建环境声明的生物；动作层生成的生物若还活着则保留，缺失则提示重跑动作。"""
        warnings: list[str] = []
        runtime = dict(record.get("runtime") or {})
        edoc = runtime.get("entities") if isinstance(runtime.get("entities"), dict) else {}
        plan_ents = [dict(e) for e in (record.get("entities") or []) if isinstance(e, dict)]
        items = [dict(i) for i in (edoc.get("items") or []) if isinstance(i, dict)]
        item_by_name = {str(i.get("name")): i for i in items if i.get("name") is not None}
        action_ids: list[int] = []
        for x in runtime.get("action_spawned_objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in action_ids:
                action_ids.append(n)
        act_doc = runtime.get("action") if isinstance(runtime.get("action"), dict) else {}
        for x in act_doc.get("spawned_objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in action_ids:
                action_ids.append(n)

        tracked_entity_ids: list[int] = []
        for item in items:
            for x in item.get("objids") or []:
                try:
                    n = int(x)
                except Exception:
                    continue
                if n not in tracked_entity_ids:
                    tracked_entity_ids.append(n)
        for x in edoc.get("spawned_objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in tracked_entity_ids:
                tracked_entity_ids.append(n)

        if not plan_ents and not tracked_entity_ids and not action_ids:
            return {"status": "noop", "rebuilt": 0, "checked": 0, "warnings": []}

        all_ids = tracked_entity_ids + [x for x in action_ids if x not in tracked_entity_ids]
        alive_map, check_info = await self._creature_alive_map(record, all_ids, warnings)
        if alive_map is None:
            warnings.append("当前后端无法回读生物存活状态，已跳过 env use 生物重建（避免重复生成）")
            return {"status": "skipped", "rebuilt": 0, "checked": 0, "warnings": warnings, "check": check_info}

        be = self.backend
        rebuilt_items: list[dict[str, Any]] = []
        new_ids_all: list[int] = []
        try:
            for ent in plan_ents:
                name = str(ent.get("name"))
                item = dict(item_by_name.get(name) or {})
                item.setdefault("name", name)
                item.setdefault("mob", ent.get("mob"))
                item["mob_id"] = int(item.get("mob_id", ent.get("mob_id")))
                expected = int(item.get("count", ent.get("count", 1)) or 1)
                item["count"] = expected
                item.setdefault("requested_world", list(ent.get("world") or []))
                item.setdefault("status", "spawned")
                item.setdefault("positions", [])
                item.setdefault("alive", [])
                old_ids: list[int] = []
                for x in item.get("objids") or []:
                    try:
                        n = int(x)
                    except Exception:
                        continue
                    if n not in old_ids:
                        old_ids.append(n)
                alive_ids = [oid for oid in old_ids if alive_map.get(oid)]
                missing = max(0, expected - len(alive_ids))
                if missing > 0:
                    if be is None or not hasattr(be, "spawn_creature"):
                        raise TestEnvError(
                            "backend_unsupported",
                            "当前后端不支持 spawn_creature，无法在 env use 时重建生物",
                            hint="更新运行时后端后重试",
                        )
                    world = item.get("requested_world") or ent.get("world")
                    if not (isinstance(world, (list, tuple)) and len(world) >= 3):
                        raise TestEnvError(
                            "use_entity_rebuild_failed",
                            f"生物 {name} 缺少可用的世界坐标，无法重建",
                            hint="检查快照 entities 数据是否完整",
                            detail={"entity": name, "requested_world": world},
                        )
                    spawn_pos = _creature_spawn_pos(world)
                    try:
                        res = await be.spawn_creature(spawn_pos, int(item["mob_id"]), int(missing))
                    except TestEnvError as exc:
                        raise TestEnvError(
                            "use_entity_rebuild_failed",
                            f"重建生物 {name} 失败: {exc.message}",
                            hint="确认游戏处于试玩态、生物 id 与坐标合法后重试 env use",
                            detail={"entity": name, "mob_id": item["mob_id"], "missing": missing, "error": exc.to_dict()},
                        ) from exc
                    except Exception as exc:
                        raise TestEnvError(
                            "use_entity_rebuild_failed",
                            f"重建生物 {name} 异常: {type(exc).__name__}: {str(exc)[:200]}",
                            detail={"entity": name, "mob_id": item["mob_id"], "missing": missing},
                        ) from exc
                    new_ids = [int(x) for x in (res or {}).get("objids") or []]
                    if not (isinstance(res, dict) and res.get("ok") and new_ids):
                        raise TestEnvError(
                            "use_entity_rebuild_failed",
                            f"重建生物 {name} 失败: {(res or {}).get('raw') or 'SpawnCreature 未返回 objid'}",
                            hint="确认游戏处于试玩态、生物 id 与坐标合法后重试 env use",
                            detail={"entity": name, "mob_id": item["mob_id"], "world": list(world)[:3], "missing": missing},
                        )
                    new_ids_all.extend(new_ids)
                    item["objids"] = alive_ids + new_ids
                    item["status"] = "spawned"
                    item["positions"] = list((res or {}).get("positions") or [])
                    item["alive"] = list((res or {}).get("alive") or [])
                    item["rebuilt"] = {"missing": missing, "new_objids": new_ids, "at": time.time()}
                    rebuilt_items.append({
                        "name": name, "mob_id": int(item["mob_id"]), "missing": missing,
                        "new_objids": new_ids, "world": list(world)[:3], "spawn_pos": spawn_pos,
                    })
                else:
                    item["objids"] = alive_ids
                    if alive_ids:
                        item["status"] = "spawned"
                item_by_name[name] = item
        except Exception as exc:
            # 已经生成的新生物若后续失败，先移除，避免半成品留在高空
            if new_ids_all and be is not None and hasattr(be, "despawn_creatures"):
                try:
                    await be.despawn_creatures(new_ids_all)
                except Exception as cleanup_exc:
                    warnings.append(f"重建失败后的生物回滚异常: {type(cleanup_exc).__name__}: {str(cleanup_exc)[:160]}")
            if isinstance(exc, TestEnvError):
                raise
            raise TestEnvError("use_entity_rebuild_failed", f"env use 重建生物失败: {type(exc).__name__}: {str(exc)[:200]}") from exc

        # 回填 items（只保留计划内和原记录里出现过的顺序，新补的按计划顺序）
        ordered_items: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for ent in plan_ents:
            name = str(ent.get("name"))
            if name in item_by_name and name not in seen_names:
                ordered_items.append(item_by_name[name])
                seen_names.add(name)
        for item in items:
            name = str(item.get("name"))
            if name in item_by_name and name not in seen_names:
                ordered_items.append(item_by_name[name])
                seen_names.add(name)
        for name, item in item_by_name.items():
            if name not in seen_names:
                ordered_items.append(item)
                seen_names.add(name)

        # 汇总当前仍归本实例管理的 entities objid
        final_entity_ids: list[int] = []
        for item in ordered_items:
            for x in item.get("objids") or []:
                try:
                    n = int(x)
                except Exception:
                    continue
                if n not in final_entity_ids:
                    final_entity_ids.append(n)

        # 动作层生成的生物：活着就继续保留；缺失的无法凭 objid 推断生物种类，提示用 env act 重跑
        alive_action_ids = [oid for oid in action_ids if alive_map.get(oid)]
        missing_action_ids = [oid for oid in action_ids if not alive_map.get(oid)]
        if missing_action_ids:
            warnings.append(
                f"动作生成的生物有 {len(missing_action_ids)} 只已不存在（objid={missing_action_ids}）；"
                "无法仅凭 objid 还原生物种类，准备好手持物/条件后可运行 modgen env act 重新生成"
            )
        if action_ids:
            runtime["action_spawned_objids"] = alive_action_ids
            runtime["action_missing_objids"] = missing_action_ids

        edoc = dict(edoc or {})
        edoc["items"] = ordered_items
        edoc["spawned_objids"] = final_entity_ids
        if ordered_items:
            edoc["status"] = "applied" if all(i.get("status") == "spawned" for i in ordered_items) else edoc.get("status", "partial")
        sync_status = "rebuilt" if rebuilt_items else "verified"
        edoc["last_sync"] = {
            "at": time.time(), "at_text": _time_text(), "status": sync_status,
            "rebuilt": rebuilt_items, "checked_objids": len(all_ids),
            "check": check_info, "warnings": list(warnings),
        }
        if "warnings" in edoc:
            edoc["warnings"] = list(edoc.get("warnings") or []) + [w for w in warnings if w not in (edoc.get("warnings") or [])]
        runtime["entities"] = edoc
        record["runtime"] = runtime
        return {
            "status": sync_status,
            "rebuilt": len(rebuilt_items),
            "rebuilt_items": rebuilt_items,
            "checked": len(all_ids),
            "kept_action_objids": alive_action_ids,
            "missing_action_objids": missing_action_ids,
            "check": check_info,
            "warnings": warnings,
        }

    async def _apply_state(self, state_plan: dict[str, Any], spec: EnvSpec) -> dict[str, Any]:
        be = self._require_backend()
        if not hasattr(be, "apply_state"):
            return {"status": "not_applied", "items": {}, "warnings": ["后端不支持 apply_state"]}
        try:
            res = await be.apply_state(state_plan, spec)
        except TestEnvError:
            raise
        except Exception as exc:
            raise TestEnvError("state_apply_failed", f"应用世界状态异常: {type(exc).__name__}: {str(exc)[:240]}") from exc
        res = dict(res or {}) if isinstance(res, dict) else {"status": "applied", "result": res}
        res.setdefault("status", "applied")
        res.setdefault("items", {})
        res.setdefault("warnings", [])
        return res

    async def _restore_baseline(self, baseline: dict[str, Any], state_ctx: dict[str, Any] | None = None) -> dict[str, Any]:
        be = self.backend
        if be is None or not hasattr(be, "restore_baseline"):
            return {"status": "skipped", "items": {}, "warnings": ["后端不支持 restore_baseline，未还原全局状态"]}
        try:
            res = await be.restore_baseline(copy.deepcopy(baseline or {}), context={"state": state_ctx})
        except Exception as exc:
            return {"status": "failed", "items": {}, "warnings": [f"还原全局状态异常: {type(exc).__name__}: {str(exc)[:200]}"]}
        res = dict(res or {}) if isinstance(res, dict) else {"status": "applied", "result": res}
        res.setdefault("status", "applied")
        res.setdefault("items", {})
        res.setdefault("warnings", [])
        return res

    async def _apply_pose(self, pose_context: dict[str, Any]) -> dict[str, Any]:
        be = self.backend
        if be is None or not hasattr(be, "apply_player_pose"):
            return {"status": "skipped", "items": {}, "warnings": ["后端不支持 apply_player_pose，未应用玩家姿态"]}
        try:
            res = await be.apply_player_pose(copy.deepcopy(pose_context))
        except Exception as exc:
            return {"status": "failed", "items": {}, "warnings": [f"应用玩家姿态异常: {type(exc).__name__}: {str(exc)[:200]}"]}
        res = dict(res or {}) if isinstance(res, dict) else {"status": "applied", "result": res}
        res.setdefault("status", "applied")
        res.setdefault("items", {})
        res.setdefault("warnings", [])
        return res

    def _cleanup_log_match(self, ref: Any) -> dict[str, Any] | None:
        s = str(ref)
        for entry in reversed(self.store.list_cleanup(limit=500)):
            iid = entry.get("instance") or entry.get("instance_id") or entry.get("id")
            if iid == s:
                return entry
        return None

    async def _check_world_identity(self, record: dict[str, Any]) -> dict[str, Any]:
        warnings: list[str] = []
        cur_world_id: str | None = None
        be = self.backend
        if be is not None and hasattr(be, "world_identity"):
            try:
                ident = await be.world_identity()
            except Exception as exc:
                ident = {"ok": False, "warnings": [f"world_identity 异常: {str(exc)[:160]}"]}
            if isinstance(ident, dict):
                warnings.extend(ident.get("warnings") or [])
                if ident.get("ok") and ident.get("world_id") is not None:
                    cur_world_id = str(ident["world_id"])
        rec_world_id = record.get("world_id")
        if rec_world_id is not None and cur_world_id is not None and str(rec_world_id) != cur_world_id:
            raise TestEnvError(
                "world_mismatch",
                f"世界身份不一致：快照记录 world_id={rec_world_id!r}，当前 world_id={cur_world_id!r}",
                hint="回到快照保存时所在世界再 env use",
                detail={"record_world_id": rec_world_id, "current_world_id": cur_world_id, "instance": record.get("id")},
            )
        if self.owid is not None and record.get("owid") is not None:
            try:
                if int(record["owid"]) != int(self.owid):
                    raise TestEnvError(
                        "world_mismatch",
                        f"OWID 不一致：快照记录 {record['owid']}，当前 {self.owid}",
                        hint="切回对应 OWID 的世界再 env use",
                        detail={"record_owid": record.get("owid"), "current_owid": self.owid, "instance": record.get("id")},
                    )
            except TestEnvError:
                raise
            except Exception:
                pass
        return {"current_world_id": cur_world_id, "record_world_id": rec_world_id, "owid": self.owid, "warnings": warnings}

    async def _abort_after_build(self, record: dict[str, Any], baseline: dict[str, Any], state_res: dict[str, Any] | None) -> dict[str, Any]:
        warnings: list[str] = []
        restore_res = await self._restore_baseline(baseline, state_res)
        warnings.extend(restore_res.get("warnings") or [])
        entity_cleanup = await self._despawn_record_entities(record, raise_on_fail=False)
        warnings.extend(entity_cleanup.get("warnings") or [])
        try:
            clear_res = await self._apply_clear_ops(record)
        except TestEnvError as exc:
            clear_err = exc.to_dict() if hasattr(exc, "to_dict") else {"kind": "cleanup_incomplete", "message": str(exc)}
            runtime = dict(record.get("runtime") or {})
            runtime.update({"phase": "build_failed", "error": clear_err})
            record["runtime"] = runtime
            try:
                self.store.update_instance(record)
            except Exception as exc2:
                warnings.append(f"更新失败实例记录异常: {str(exc2)[:160]}")
            log = self.store.append_cleanup({
                "instance": record.get("id"),
                "mode": "new_rollback",
                "cleared": False,
                "error": clear_err,
                "restore": restore_res,
                "warnings": warnings,
            })
            return {"cleaned": False, "record_deleted": False, "cleanup_error": clear_err, "restore": restore_res, "cleanup_log": log, "warnings": warnings}
        log = self.store.append_cleanup({
            "instance": record.get("id"),
            "mode": "new_rollback",
            "cleared": True,
            "cleanup": clear_res,
            "entity_cleanup": entity_cleanup,
            "restore": restore_res,
            "warnings": warnings,
        })
        try:
            self.store.delete_instance(record["id"])
            deleted = True
        except Exception as exc:
            deleted = False
            warnings.append(f"删除回滚记录失败: {str(exc)[:160]}")
        return {"cleaned": True, "record_deleted": deleted, "cleanup": clear_res,
                "entity_cleanup": entity_cleanup, "restore": restore_res,
                "cleanup_log": log, "warnings": warnings}

    # ------------------------------------------------------------------ #
    # env new
    # ------------------------------------------------------------------ #
    async def new(
        self,
        spec: EnvSpec | dict[str, Any],
        origin: Any = None,
        *,
        name: str | None = None,
        dry_run: bool = False,
        keep: bool = False,
        alt: int = 150,
    ) -> dict[str, Any]:
        spec_obj = spec if isinstance(spec, EnvSpec) else EnvSpec.from_dict(spec)
        be = None
        if not dry_run:
            actives = self.store.active_instances()
            if actives:
                ids = [r.get("id") for r in actives]
                raise TestEnvError(
                    "active_env_exists",
                    f"已有 active 测试环境: {', '.join(str(x) for x in ids)}",
                    hint="先 env end <ref>（可加 --keep）再建新环境；同一时间只允许一套真正激活的环境",
                    detail={"active": ids},
                )
            be = self._require_backend()
        if origin is None:
            base = (0, int(alt), 0)
            if not dry_run and hasattr(be, "read_player_pos"):
                try:
                    ppos = await be.read_player_pos()
                    if ppos is not None and len(ppos) >= 3:
                        # 默认建在玩家附近（x + 24, alt, 玩家 z）：出生点附近区块通常已加载；
                        # 跳过绝对原点 (0,alt,0)，那些远区块可能未加载并返回 4095。
                        base = (
                            int(math.floor(float(ppos[0]))) + 24,
                            int(alt),
                            int(math.floor(float(ppos[2]))),
                        )
                except Exception:
                    base = (0, int(alt), 0)
            origin_use = allocate_origin(
                self.store, spec_obj.inner, owid=self.owid, world_id=self.world_id,
                base=base,
            )
        else:
            origin_use = origin
        plan = plan_env(spec_obj, origin_use, resolver=self.resolver)
        origin_t = plan.frame.origin.int_tuple()
        if dry_run:
            return {
                "dry_run": True,
                "origin": list(origin_t),
                "plan": plan.to_dict(include_ops=False),
                "instance": None,
                "warnings": list(plan.warnings),
            }

        world = self._require_world()
        await self._check_area_empty(plan)
        baseline = await be.capture_baseline({
            "spec": spec_obj.to_dict(),
            "origin": list(origin_t),
            "owid": self.owid,
            "world_id": self.world_id,
        }) if hasattr(be, "capture_baseline") else {}
        if not isinstance(baseline, dict):
            baseline = {}
        if baseline.get("player_pos") is None:
            raise TestEnvError(
                "player_pos_unavailable",
                "建环境前读取玩家原位置失败，无法保证结束测试时送回原位",
                hint="确认游戏处于试玩态且 mwce_base Lua/UGC 通道可用；未写入任何方块",
                detail={"baseline_warnings": baseline.get("warnings") or []},
            )

        world_id_eff = self.world_id if self.world_id is not None else baseline.get("world_id")
        cleanup_policy = "keep" if keep else spec_obj.cleanup
        rec = self.store.create_instance(
            spec_obj, origin_t, plan=plan, world_id=world_id_eff, owid=self.owid,
            baseline=baseline, runtime={"phase": "building"}, name=name,
            cleanup_policy=cleanup_policy,
        )
        # 1) 写方块（含回滚）
        try:
            build_res = await self._apply_build_ops(plan)
        except TestEnvError as exc:
            rb = (exc.detail or {}).get("rollback") or {}
            if rb.get("ok", True):
                try:
                    self.store.delete_instance(rec["id"])
                    exc.detail = dict(exc.detail or {})
                    exc.detail["instance_deleted"] = True
                except Exception:
                    pass
                self.store.append_cleanup({"instance": rec["id"], "mode": "new_build_failed", "cleared": True, "rollback": rb})
            else:
                runtime = dict(rec.get("runtime") or {})
                runtime.update({"phase": "build_failed", "error": exc.to_dict(), "rollback": rb})
                rec["runtime"] = runtime
                try:
                    self.store.update_instance(rec)
                except Exception:
                    pass
                self.store.append_cleanup({"instance": rec["id"], "mode": "new_build_failed", "cleared": False, "rollback": rb})
                exc.detail = dict(exc.detail or {})
                exc.detail["instance_kept_for_cleanup"] = rec["id"]
            raise

        # 2) 应用全局状态
        try:
            state_res = await self._apply_state(plan.state_plan, spec_obj)
        except Exception as exc:
            abort = await self._abort_after_build(rec, baseline, state_res=None)
            err = exc if isinstance(exc, TestEnvError) else TestEnvError("state_apply_failed", f"应用全局状态失败: {exc}")
            err.detail = dict(err.detail or {})
            err.detail.update({"instance": rec["id"], "abort": abort})
            raise err from exc

        # 2.5) 生成生物（限制笼方块已在 build_ops 里写好）
        try:
            rec, spawn_res = await self._spawn_entities(rec, plan)
        except TestEnvError as exc:
            abort = await self._abort_after_build(rec, baseline, state_res=state_res)
            exc.detail = dict(exc.detail or {})
            exc.detail.update({"instance": rec["id"], "abort": abort})
            raise

        # 3) 传送玩家
        try:
            tele_res = await self._teleport(plan.player_station_world)
        except TestEnvError as exc:
            abort = await self._abort_after_build(rec, baseline, state_res=state_res)
            raise TestEnvError(
                "teleport_failed",
                f"建环境成功但传送玩家进环境失败: {exc.message}",
                hint="环境已尝试回滚；若回滚不完整见 detail.abort",
                detail={"teleport_error": exc.detail, "instance": rec["id"], "abort": abort},
            ) from exc

        # 4) 玩家初始姿态（未验证项显式标 pending）
        pose_ctx = {"player": plan.to_dict(include_ops=False)["player"], "spec": spec_obj.to_dict()}
        pose_res = await self._apply_pose(pose_ctx)
        # 4.5) 动作层：环境已建好、玩家已就位后执行声明动作；失败不自动清场
        action_res = await self._execute_action(rec, spec_obj)
        warnings = list(plan.warnings) + list(baseline.get("warnings") or [])
        warnings += list(state_res.get("warnings") or [])
        warnings += list(spawn_res.get("warnings") or [])
        warnings += list(pose_res.get("warnings") or [])
        warnings += list(action_res.get("warnings") or [])
        tracked_action_mobs: list[int] = []
        for x in action_res.get("spawned_objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in tracked_action_mobs:
                tracked_action_mobs.append(n)
        runtime = {
            "phase": "active",
            "build": build_res,
            "state": state_res,
            "entities": spawn_res,
            "teleport": tele_res,
            "pose": pose_res,
            "action": action_res,
            "warnings": warnings,
            "started_at": time.time(),
            "started_at_text": _time_text(),
        }
        if tracked_action_mobs:
            runtime["action_spawned_objids"] = tracked_action_mobs
        rec["runtime"] = runtime
        rec = self.store.update_instance(rec)
        return {
            "dry_run": False,
            "origin": list(origin_t),
            "instance": rec,
            "plan": plan.to_dict(include_ops=False),
            "action": action_res,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------ #
    # 动作层执行
    # ------------------------------------------------------------------ #
    def _action_plans_for(self, rec: dict[str, Any], spec_obj: EnvSpec) -> list[dict[str, Any]]:
        state_plan = rec.get("state_plan") or {}
        if isinstance(state_plan.get("actions"), list):
            return copy.deepcopy(state_plan["actions"])
        if state_plan.get("action") is not None:
            return [copy.deepcopy(state_plan["action"])]
        if spec_obj.actions is not None:
            return [a.to_dict() for a in spec_obj.actions]
        if spec_obj.action is not None:
            return [spec_obj.action.to_dict()]
        return []

    def _action_context(self, rec: dict[str, Any], spec_obj: EnvSpec) -> dict[str, Any]:
        action_plans = self._action_plans_for(rec, spec_obj)
        return {
            "instance_id": rec.get("id"),
            "action": copy.deepcopy(action_plans[0]) if action_plans else None,
            "actions": action_plans,
            "spec": spec_obj.to_dict(),
            "objects": copy.deepcopy(rec.get("objects") or []),
            "player": copy.deepcopy(rec.get("player") or {}),
            "origin": list(rec.get("origin") or []),
            "outer_world": copy.deepcopy(rec.get("outer_world") or {}),
        }

    async def _execute_action(self, rec: dict[str, Any], spec_obj: EnvSpec) -> dict[str, Any]:
        """按顺序执行动作流水线；任一步失败即停，只记结果不抛异常、不自动结束环境。"""
        plans = self._action_plans_for(rec, spec_obj)
        executable = [p for p in plans if isinstance(p, dict) and p.get("type") != "none"]
        if not executable:
            return {"executed": False, "status": "noop", "ok": True, "type": "none"}
        if self.action_executor is None:
            out = {
                "executed": False, "status": "not_executed", "ok": False,
                "type": executable[0].get("type"), "error_kind": "action_executor_unavailable",
                "error": "未注入动作执行器，动作未执行",
                "hint": "真实游戏会话下由 modgen env new/act 自动注入执行器；离线/假运行时只验证规划",
            }
            if len(executable) > 1 or len(plans) > 1:
                out["pipeline"] = True
                out["total_steps"] = len(plans)
            return out

        base_ctx = self._action_context(rec, spec_obj)
        steps_out: list[dict[str, Any]] = []
        all_warnings: list[str] = []
        all_spawned: list[int] = []
        completed = 0
        executed_any = False
        failing: dict[str, Any] | None = None
        failing_idx: int | None = None
        is_pipeline = len(executable) > 1 or len(plans) > 1

        for i, plan in enumerate(plans):
            typ = plan.get("type")
            if typ == "none":
                step_res: dict[str, Any] = {
                    "executed": False, "ok": True, "status": "noop", "type": "none",
                }
            else:
                ctx = dict(base_ctx)
                ctx["action"] = copy.deepcopy(plan)
                ctx["actions"] = copy.deepcopy(plans)
                ctx["action_index"] = i + 1
                ctx["action_total"] = len(plans)
                ctx["pipeline"] = is_pipeline
                try:
                    res = await self.action_executor(ctx)
                except Exception as exc:
                    res = {
                        "ok": False, "type": typ, "stage": "action",
                        "error_kind": "action_failed",
                        "error": f"动作执行异常: {type(exc).__name__}: {str(exc)[:300]}",
                        "hint": "检查游戏是否处于试玩/准星捕获态与 mwrc 连接",
                    }
                if not isinstance(res, dict):
                    res = {"ok": bool(res), "raw": res}
                step_res = dict(res)
                step_res.setdefault("type", typ)
                step_res["executed"] = bool(step_res.get("executed", True))
                step_res["ok"] = bool(step_res.get("ok"))
                executed_any = executed_any or step_res["executed"]
            step_res["index"] = i + 1
            steps_out.append(step_res)

            for w in step_res.get("warnings") or []:
                if w not in all_warnings:
                    all_warnings.append(w)
            for x in step_res.get("spawned_objids") or []:
                try:
                    n = int(x)
                except Exception:
                    continue
                if n not in all_spawned:
                    all_spawned.append(n)

            if typ != "none":
                if step_res.get("executed") and step_res.get("ok"):
                    completed += 1
                if not step_res.get("ok"):
                    failing = step_res
                    failing_idx = i + 1
                    break

        total = len(plans)
        if failing is not None:
            out = dict(failing)
            out["executed"] = bool(executed_any)
            out["ok"] = False
            out["steps"] = steps_out
            out["total_steps"] = total
            out["completed_steps"] = completed
            out["failed_step_index"] = failing_idx
            out["failed_step"] = copy.deepcopy(failing)
            out["pipeline"] = is_pipeline
            if all_spawned:
                out["spawned_objids"] = all_spawned
            if all_warnings:
                out["warnings"] = all_warnings
            return out

        if len(plans) == 1:
            out = dict(steps_out[0])
            out["executed"] = bool(out.get("executed", True))
            out["ok"] = True
            out["total_steps"] = 1
            out["completed_steps"] = 1
            if all_spawned:
                out["spawned_objids"] = all_spawned
            if all_warnings and not out.get("warnings"):
                out["warnings"] = all_warnings
            return out

        out = {
            "executed": bool(executed_any),
            "ok": True,
            "type": "pipeline",
            "pipeline": True,
            "steps": steps_out,
            "total_steps": total,
            "completed_steps": completed,
        }
        if all_spawned:
            out["spawned_objids"] = all_spawned
        if all_warnings:
            out["warnings"] = all_warnings
        return out

    async def run_action(self, ref: Any = None) -> dict[str, Any]:
        """在 active 环境上单独重跑声明动作（不重建方块、不改变生命周期）。"""
        if ref is None:
            actives = self.store.active_instances()
            if not actives:
                raise TestEnvError("not_found", "当前没有 active 测试环境", hint="先 modgen env new ...")
            if len(actives) > 1:
                ids = [r.get("id") for r in actives]
                raise TestEnvError("ambiguous_instance", "存在多个 active 实例，必须显式指定 ref", detail={"candidates": ids})
            rec = actives[0]
        else:
            rec = self.store.get_instance(ref)
            if rec is None:
                raise TestEnvError("not_found", f"找不到测试环境: {ref!r}", hint="用 modgen env list 查看环境")
            if rec.get("state") != "active":
                raise TestEnvError("not_active", f"{rec.get('id')} 当前不是 active 状态（{rec.get('state')}）",
                                    hint=f"先 modgen env use {rec.get('id')} 激活后再执行动作")
        spec_obj = EnvSpec.from_dict(rec.get("spec") or {})
        action_res = await self._execute_action(rec, spec_obj)
        runtime = dict(rec.get("runtime") or {})
        runtime["action"] = action_res
        tracked = list(runtime.get("action_spawned_objids") or [])
        for x in action_res.get("spawned_objids") or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in tracked:
                tracked.append(n)
        if tracked:
            runtime["action_spawned_objids"] = tracked
        runtime["last_action"] = {
            "at": time.time(),
            "at_text": _time_text(),
            "result": action_res,
        }
        rec["runtime"] = runtime
        rec = self.store.update_instance(rec)
        return {
            "ok": bool(action_res.get("ok")),
            "instance_id": rec.get("id"),
            "action": action_res,
            "warnings": list(action_res.get("warnings") or []),
        }

    # ------------------------------------------------------------------ #
    # env end
    # ------------------------------------------------------------------ #
    async def end(self, ref: Any = None, *, keep: bool | None = None) -> dict[str, Any]:
        if ref is None:
            actives = self.store.active_instances()
            if not actives:
                return {"status": "already_ended", "already_ended": True, "instance": None, "cleared": False, "warnings": []}
            if len(actives) > 1:
                ids = [r.get("id") for r in actives]
                raise TestEnvError("ambiguous_instance", "存在多个 active 实例，必须显式指定 ref", detail={"candidates": ids})
            rec = actives[0]
        else:
            rec = self.store.get_instance(ref)
            if rec is None:
                log = self._cleanup_log_match(ref)
                if log is not None:
                    return {"status": "already_ended", "already_ended": True, "instance": None, "cleared": False, "cleanup_log": log, "warnings": []}
                raise TestEnvError(
                    "not_found", f"找不到测试环境: {ref!r}",
                    hint="用 modgen env list 查看实例/快照；已结束的环境不会重复清场",
                )
            if rec.get("state") == "kept":
                return {"status": "already_ended", "already_ended": True, "instance": rec, "cleared": False, "warnings": []}

        warnings: list[str] = []
        baseline = rec.get("baseline") or {}
        runtime = dict(rec.get("runtime") or {})
        # 1) 先送回玩家
        tele_res = None
        player_pos = baseline.get("player_pos")
        if player_pos is not None:
            try:
                tele_res = await self._teleport(player_pos)
            except TestEnvError as exc:
                runtime["end_failed"] = {"at": time.time(), "kind": "restore_player_failed", "teleport_error": exc.detail}
                rec["runtime"] = runtime
                try:
                    rec = self.store.update_instance(rec)
                except Exception:
                    pass
                raise TestEnvError(
                    "restore_player_failed",
                    f"结束测试时传送玩家回原位失败，环境保持 active 未清场: {exc.message}",
                    hint="确认玩家能传送离开后再重试 env end",
                    detail={"teleport_error": exc.detail, "instance": rec["id"]},
                ) from exc
        else:
            warnings.append("基线没有记录玩家原位置，本次未执行传送回原位")

        # 2) 还原全局状态
        restore_res = await self._restore_baseline(baseline, runtime.get("state"))
        warnings.extend(restore_res.get("warnings") or [])

        keep_effective = bool(keep) if keep is not None else (rec.get("cleanup_policy") == "keep")
        if keep_effective:
            runtime["end"] = {
                "status": "kept",
                "kept": True,
                "ended_at": time.time(),
                "ended_at_text": _time_text(),
                "teleport": tele_res,
                "state_restore": restore_res,
                "warnings": warnings,
            }
            runtime["phase"] = "kept"
            rec["runtime"] = runtime
            rec = self.store.update_instance(rec)
            rec = self.store.freeze_instance(rec["id"])
            log = self.store.append_cleanup({
                "instance": rec["id"], "mode": "end", "kept": True, "cleared": False,
                "player_returned": tele_res is not None, "warnings": warnings,
            })
            return {
                "status": "kept", "already_ended": False, "kept": True, "cleared": False,
                "instance": rec, "teleport": tele_res, "state_restore": restore_res,
                "cleanup_log": log, "warnings": warnings,
            }

        # 3) 清场：先移除生成的生物，再清方块
        try:
            entity_cleanup = await self._despawn_record_entities(rec)
        except TestEnvError as exc:
            runtime = dict(rec.get("runtime") or runtime)
            runtime["end_failed"] = {
                "at": time.time(), "kind": exc.kind, "error": exc.to_dict(),
                "teleport": tele_res, "state_restore": restore_res, "warnings": warnings,
            }
            rec["runtime"] = runtime
            try:
                rec = self.store.update_instance(rec)
            except Exception as e2:
                warnings.append(f"更新失败记录异常: {str(e2)[:160]}")
            log = self.store.append_cleanup({
                "instance": rec.get("id"), "mode": "end", "kept": False, "cleared": False,
                "entity_error": exc.to_dict(), "warnings": warnings,
            })
            exc.detail = dict(exc.detail or {})
            exc.detail.update({"instance": rec.get("id"), "cleanup_log": log})
            raise
        try:
            clear_res = await self._apply_clear_ops(rec)
        except TestEnvError as exc:
            runtime = dict(rec.get("runtime") or runtime)
            runtime["end_failed"] = {
                "at": time.time(), "kind": exc.kind, "error": exc.to_dict(),
                "teleport": tele_res, "state_restore": restore_res, "warnings": warnings,
            }
            rec["runtime"] = runtime
            try:
                rec = self.store.update_instance(rec)
            except Exception as e2:
                warnings.append(f"更新失败记录异常: {str(e2)[:160]}")
            log = self.store.append_cleanup({
                "instance": rec.get("id"), "mode": "end", "kept": False, "cleared": False,
                "residual_count": len((exc.detail or {}).get("residual", [])),
                "residual": (exc.detail or {}).get("residual", []),
                "warnings": warnings,
            })
            exc.detail = dict(exc.detail or {})
            exc.detail.update({"instance": rec.get("id"), "cleanup_log": log})
            raise

        log = self.store.append_cleanup({
            "instance": rec["id"], "mode": "end", "kept": False, "cleared": True,
            "cleanup": clear_res, "entity_cleanup": entity_cleanup,
            "player_returned": tele_res is not None, "warnings": warnings,
        })
        ended_id = rec["id"]
        self.store.delete_instance(ended_id)
        return {
            "status": "ended", "already_ended": False, "kept": False, "cleared": True,
            "instance": None, "ended_instance": ended_id, "teleport": tele_res,
            "state_restore": restore_res, "entity_cleanup": entity_cleanup,
            "cleanup": clear_res, "cleanup_log": log, "warnings": warnings,
        }

    # ------------------------------------------------------------------ #
    # env delete
    # ------------------------------------------------------------------ #
    async def delete(self, ref: Any) -> dict[str, Any]:
        rec = self.store.get_instance(ref)
        if rec is None:
            log = self._cleanup_log_match(ref)
            return {
                "status": "already_deleted", "deleted": False, "already_deleted": True,
                "id": str(ref), "cleanup_log": log, "warnings": [],
            }
        warnings: list[str] = []
        is_active = rec.get("state") == "active"
        tele_res = None
        restore_res = None
        if is_active:
            baseline = rec.get("baseline") or {}
            player_pos = baseline.get("player_pos")
            if player_pos is not None:
                try:
                    tele_res = await self._teleport(player_pos)
                except TestEnvError as exc:
                    raise TestEnvError(
                        "restore_player_failed",
                        f"删除 active 环境前传送玩家回原位失败，未清场: {exc.message}",
                        hint="确认玩家能传送离开后重试 env delete",
                        detail={"teleport_error": exc.detail, "instance": rec["id"]},
                    ) from exc
            else:
                warnings.append("基线没有记录玩家原位置，删除 active 环境时未执行传送回原位")
            restore_res = await self._restore_baseline(baseline, (rec.get("runtime") or {}).get("state"))
            warnings.extend(restore_res.get("warnings") or [])
        try:
            entity_cleanup = await self._despawn_record_entities(rec)
        except TestEnvError as exc:
            log = self.store.append_cleanup({
                "instance": rec.get("id"), "mode": "delete", "state": rec.get("state"), "cleared": False,
                "entity_error": exc.to_dict(), "warnings": warnings,
            })
            exc.detail = dict(exc.detail or {})
            exc.detail.update({"instance": rec.get("id"), "cleanup_log": log})
            raise
        try:
            clear_res = await self._apply_clear_ops(rec)
        except TestEnvError as exc:
            if is_active:
                runtime = dict(rec.get("runtime") or {})
                runtime["delete_failed"] = {"at": time.time(), "error": exc.to_dict(), "teleport": tele_res, "state_restore": restore_res, "warnings": warnings}
                rec["runtime"] = runtime
                try:
                    self.store.update_instance(rec)
                except Exception as e2:
                    warnings.append(f"更新失败记录异常: {str(e2)[:160]}")
            log = self.store.append_cleanup({
                "instance": rec.get("id"), "mode": "delete", "state": rec.get("state"), "cleared": False,
                "residual_count": len((exc.detail or {}).get("residual", [])),
                "residual": (exc.detail or {}).get("residual", []),
                "warnings": warnings,
            })
            exc.detail = dict(exc.detail or {})
            exc.detail.update({"instance": rec.get("id"), "cleanup_log": log})
            raise
        log = self.store.append_cleanup({
            "instance": rec["id"], "mode": "delete", "state": rec.get("state"), "cleared": True,
            "cleanup": clear_res, "entity_cleanup": entity_cleanup,
            "player_returned": tele_res is not None, "warnings": warnings,
        })
        self.store.delete_instance(rec["id"])
        return {
            "status": "deleted", "deleted": True, "already_deleted": False,
            "instance": rec, "cleared": True, "teleport": tele_res,
            "state_restore": restore_res, "entity_cleanup": entity_cleanup,
            "cleanup": clear_res, "cleanup_log": log, "warnings": warnings,
        }

    # ------------------------------------------------------------------ #
    # env use
    # ------------------------------------------------------------------ #
    async def use(self, ref: Any) -> dict[str, Any]:
        rec = self.store.get_instance(ref)
        if rec is None:
            raise TestEnvError("not_found", f"找不到测试环境: {ref!r}", hint="用 modgen env list 查看已保留快照")
        warnings: list[str] = []
        ident = await self._check_world_identity(rec)
        warnings.extend(ident.get("warnings") or [])
        was_kept = rec.get("state") != "active"
        if was_kept:
            others = [r for r in self.store.active_instances() if r.get("id") != rec.get("id")]
            if others:
                ids = [r.get("id") for r in others]
                raise TestEnvError(
                    "active_env_exists",
                    f"当前已有 active 环境 {ids[0]}，不能直接切换到 {rec.get('id')}",
                    hint="先 env end 当前环境（可 --keep），再 env use 目标快照",
                    detail={"active": ids, "target": rec.get("id")},
                )
            rec = self.store.reactivate_instance(rec["id"])
        try:
            repair_res = await self._repair_record(rec)
            entity_sync_res = await self._sync_record_entities_for_use(rec)
            warnings += list(entity_sync_res.get("warnings") or [])
            station_world = (rec.get("player") or {}).get("station_world")
            tele_res = None
            if station_world is not None:
                tele_res = await self._teleport(station_world)
            else:
                warnings.append("快照没有保存玩家站位，未传送")
        except Exception:
            if was_kept:
                try:
                    self.store.freeze_instance(rec["id"])
                except Exception as e2:
                    warnings.append(f"回退 kept 状态失败: {str(e2)[:160]}")
            raise
        spec = EnvSpec.from_dict(rec.get("spec") or {})
        try:
            state_res = await self._apply_state(rec.get("state_plan") or {}, spec)
        except TestEnvError as exc:
            state_res = {"status": "failed", "items": {}, "warnings": [exc.message]}
        pose_res = await self._apply_pose({"player": rec.get("player") or {}, "spec": rec.get("spec") or {}})
        warnings += list(repair_res.get("warnings") or [])
        warnings += list(state_res.get("warnings") or [])
        warnings += list(pose_res.get("warnings") or [])
        runtime = dict(rec.get("runtime") or {})
        runtime.update({
            "phase": "active",
            "last_use": {
                "at": time.time(),
                "at_text": _time_text(),
                "from_state": "kept" if was_kept else "active",
                "repair": repair_res,
                "entities": entity_sync_res,
                "teleport": tele_res,
                "state": state_res,
                "pose": pose_res,
                "warnings": warnings,
            },
        })
        rec["runtime"] = runtime
        rec = self.store.update_instance(rec)
        named_targets = {}
        for o in rec.get("objects") or []:
            named_targets[o.get("name")] = {
                "click_world": o.get("click_world"),
                "click_local": o.get("click_local"),
                "click_target": o.get("click_target"),
                "status": o.get("status"),
                "anchor_local": o.get("anchor_local"),
            }
        return {
            "status": "already_active" if not was_kept else "activated",
            "already_active": not was_kept,
            "instance": rec,
            "named_targets": named_targets,
            "stations_world": rec.get("stations_world") or {},
            "repair": repair_res,
            "entities": entity_sync_res,
            "teleport": tele_res,
            "state": state_res,
            "pose": pose_res,
            "warnings": warnings,
        }
