"""MWCE 底座 v0：统一契约 + 通道适配 + 会话/动作/产物/能力表。"""
from __future__ import annotations

from .actions import (
    ActionContext,
    ActionError,
    ActionExecutor,
    ActionOutcome,
    ActionSpec,
    ConditionResult,
)
from .artifacts import ArtifactStore, TestRun, Testbed, default_testbed_root
from .builtin import default_executor, register_builtin_actions
from .capabilities import Capability, CapabilityRegistry, base_registry
from .channels import (
    BridgeLuaChannel,
    ChannelError,
    InputChannel,
    LuaChannel,
    LuaWorldChannel,
    MCPLuaChannel,
    MwctlInputChannel,
    MwctlSnapChannel,
    SnapChannel,
    WorldChannel,
    parse_json_output,
    parse_state_text,
)
from .cli import cmd_base
from .result import ErrorInfo, Result, StepTimer, exception_result, fail_result, ok_result
from .session import GameSession, SessionSnapshot
from .state import Coordinate, CursorMode, CursorPolicy, GameState, Observation
from .version import BASE_VERSION, CAPABILITIES_SCHEMA, RESULT_SCHEMA, TESTRUN_SCHEMA

__all__ = [
    "BASE_VERSION",
    "RESULT_SCHEMA",
    "CAPABILITIES_SCHEMA",
    "TESTRUN_SCHEMA",
    "ErrorInfo",
    "Result",
    "StepTimer",
    "ok_result",
    "fail_result",
    "exception_result",
    "GameState",
    "CursorMode",
    "CursorPolicy",
    "Coordinate",
    "Observation",
    "ChannelError",
    "LuaChannel",
    "BridgeLuaChannel",
    "MCPLuaChannel",
    "WorldChannel",
    "LuaWorldChannel",
    "InputChannel",
    "MwctlInputChannel",
    "SnapChannel",
    "MwctlSnapChannel",
    "parse_json_output",
    "parse_state_text",
    "SessionSnapshot",
    "GameSession",
    "ConditionResult",
    "ActionError",
    "ActionOutcome",
    "ActionContext",
    "ActionSpec",
    "ActionExecutor",
    "register_builtin_actions",
    "default_executor",
    "TestRun",
    "ArtifactStore",
    "Testbed",
    "default_testbed_root",
    "Capability",
    "CapabilityRegistry",
    "base_registry",
    "cmd_base",
]
