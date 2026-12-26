# AGENTS.md — 给 Codex / 其它 agent 的入口

这个目录是《迷你世界》PC 1.61 的 AI 模组生成工具链 **迷你造物引擎 MWCE（miniworld-ce）**。

**先读 `SKILL.md`**（AI 主入口：命令速查、工作流、红线），再按需查 `references/`。
人读的安装/启动说明在 `README.md`。

三条要点：
- Python 用 `third_party\mwrc-main\.venv\Scripts\python.exe`（没建见 README「在新机器上安装」）
- 开工前：`mwrc\start.ps1` → `mwrc\mw.ps1 ping` → `modgen\modgen.py state`
- 主力命令是 `modgen\modgen.py`（`run / heal / texture / prefab / modpack / blueprint / world / trigger`）