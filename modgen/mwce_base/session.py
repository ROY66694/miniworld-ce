"""MWCE 底座 v0：GameSession 会话对象。

GameSession 是领域插件看到的统一会话入口：
- 会话信息（是否 vdesk / 本进程与游戏所在会话）；
- 当前观测 Observation（由输入通道的 mwctl state 得到）；
- 四类通道（Lua / World / Input / Snap）按需懒加载；
- 产物目录（ArtifactStore）。

崩溃恢复、游戏启动/退出、mwrc 注入重连等运行时生命周期不在这里实现，
由底层框架提供；GameSession 只暴露契约与逃生口。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .artifacts import ArtifactStore
from .channels import (
    InputChannel,
    LuaChannel,
    LuaWorldChannel,
    MCPLuaChannel,
    MwctlInputChannel,
    MwctlSnapChannel,
    SnapChannel,
    WorldChannel,
)
from .state import Observation


@dataclass
class SessionSnapshot:
    """会话快照；字段与 modgen.session_info()/mwctl.session_status() 对齐。"""

    session: int | None = None
    caller_session: int | None = None
    vdesk: bool | None = None
    vdesk_session: int | None = None
    game_session: int | None = None
    game_sessions: list[int] = field(default_factory=list)
    downgraded: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {
            "session": self.session,
            "caller_session": self.caller_session,
            "vdesk": self.vdesk,
            "vdesk_session": self.vdesk_session,
            "game_session": self.game_session,
            "game_sessions": list(self.game_sessions),
            "downgraded": bool(self.downgraded),
        }
        # 保留 provider 返回的额外诊断字段，避免适配层丢信息
        for k, v in self.raw.items():
            out.setdefault(k, v)
        return out

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "SessionSnapshot":
        d = dict(value or {})
        gs = d.get("game_sessions")
        return cls(
            session=d.get("session"),
            caller_session=d.get("caller_session"),
            vdesk=d.get("vdesk"),
            vdesk_session=d.get("vdesk_session"),
            game_session=d.get("game_session"),
            game_sessions=list(gs) if isinstance(gs, (list, tuple)) else [],
            downgraded=bool(d.get("downgraded")),
            raw=d,
        )


SessionInfoProvider = Callable[[], dict[str, Any] | SessionSnapshot | None]


class GameSession:
    """领域动作使用的会话门面；构造时不连接 mwrc，不启动任何子进程。"""

    def __init__(
        self,
        *,
        name: str = "local",
        session_info_fn: SessionInfoProvider | None = None,
        input_channel: InputChannel | None = None,
        lua_channel: LuaChannel | None = None,
        world_channel: WorldChannel | None = None,
        snap_channel: SnapChannel | None = None,
        artifacts: ArtifactStore | None = None,
    ) -> None:
        self.name = name
        self._session_info_fn = session_info_fn
        self._input = input_channel
        self._lua = lua_channel
        self._world = world_channel
        self._snap = snap_channel
        self._artifacts = artifacts
        self._info_override: SessionSnapshot | None = None

    # ---- channels: lazy so manifest/info don't spawn anything ----
    @property
    def input(self) -> InputChannel:
        if self._input is None:
            self._input = MwctlInputChannel()
        return self._input

    @property
    def lua(self) -> LuaChannel:
        if self._lua is None:
            self._lua = MCPLuaChannel()
        return self._lua

    @property
    def world(self) -> WorldChannel:
        if self._world is None:
            self._world = LuaWorldChannel(self.lua)
        return self._world

    @property
    def snap(self) -> SnapChannel:
        if self._snap is None:
            self._snap = MwctlSnapChannel(self.input)
        return self._snap

    @property
    def artifacts(self) -> ArtifactStore:
        if self._artifacts is None:
            self._artifacts = ArtifactStore()
        return self._artifacts

    def channels(self) -> dict[str, str]:
        """列出通道及其来源（不触发懒加载）。"""
        return {
            "input": type(self._input).__name__ if self._input is not None else "MwctlInputChannel(default)",
            "lua": type(self._lua).__name__ if self._lua is not None else "MCPLuaChannel(default)",
            "world": type(self._world).__name__ if self._world is not None else "LuaWorldChannel(default)",
            "snap": type(self._snap).__name__ if self._snap is not None else "MwctlSnapChannel(default)",
        }

    # ---- session info / observation ----
    def info(self) -> SessionSnapshot:
        if self._info_override is not None:
            return self._info_override
        if self._session_info_fn is not None:
            try:
                val = self._session_info_fn()
            except Exception as exc:
                return SessionSnapshot(raw={"probe_error": f"{type(exc).__name__}: {str(exc)[:240]}"})
            if isinstance(val, SessionSnapshot):
                snap = SessionSnapshot(
                    session=val.session,
                    caller_session=val.caller_session,
                    vdesk=val.vdesk,
                    vdesk_session=val.vdesk_session,
                    game_session=val.game_session,
                    game_sessions=list(val.game_sessions),
                    downgraded=val.downgraded,
                    raw=val.to_dict(),
                )
                self._info_override = snap
                return snap
            snap = SessionSnapshot.from_dict(val if isinstance(val, dict) else {})
            self._info_override = snap
            return snap
        return SessionSnapshot(raw={"note": "未注入 session_info_fn；仅报告通道级信息"})

    def session_dict(self) -> dict[str, Any]:
        return self.info().to_dict()

    async def observe(self) -> Observation:
        obs = await self.input.observe()
        obs.session = self.session_dict()
        return obs

    async def ensure_play(self, *, timeout: float = 15.0, retries: int = 4) -> dict[str, Any]:
        return await self.input.ensure_play(timeout=timeout, retries=retries)
