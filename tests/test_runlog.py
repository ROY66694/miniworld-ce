# -*- coding: utf-8 -*-
"""runlog.py 本地单测（纯标准库；Linux 云主机可跑，Windows 同样可跑）。

    python tests/test_runlog.py -v
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "tools") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools"))

import runlog  # noqa: E402


class RunlogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mwce_runlog_test_")
        os.environ["MWCE_RUNLOG_ROOT"] = self.tmp
        os.environ.pop("MWCE_ROUND_ID", None)
        os.environ["TEMP"] = self.tmp  # user_hint.txt -> <tmp>/mwce_vdesk/user_hint.txt

    def tearDown(self):
        os.environ.pop("MWCE_RUNLOG_ROOT", None)
        os.environ.pop("TEMP", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------------
    def test_new_round_layout_and_emit(self):
        rid = runlog.new_round({"session_id": 10, "host_pid": 1234})
        self.assertTrue(rid)
        rd = os.path.join(self.tmp, rid)
        for name in ("round.json", "events.jsonl", "run.log", "shots"):
            self.assertTrue(os.path.exists(os.path.join(rd, name)), name)
        self.assertEqual(runlog.current_round_id(), rid)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "index.tsv")))
        with open(os.path.join(self.tmp, "current.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), rid)

        rec = runlog.emit("mwrc", "inject", "InjectorAPC exit 0", detail={"pid": 123}, dur_ms=42)
        self.assertEqual(rec["seq"], 2)  # seq 1 = 轮次开始
        self.assertEqual(rec["round"], rid)
        self.assertEqual(rec["dur_ms"], 42)
        self.assertEqual(rec["detail"], {"pid": 123})
        for k in ("ts", "round", "seq", "src", "cat", "level", "msg", "detail", "dur_ms"):
            self.assertIn(k, rec)

        evs = runlog.read_events(rid)
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[-1]["msg"], "InjectorAPC exit 0")
        with open(os.path.join(rd, "run.log"), encoding="utf-8") as f:
            txt = f.read()
        self.assertIn("InjectorAPC exit 0", txt)
        self.assertIn("(42ms)", txt)
        rj = json.loads(open(os.path.join(rd, "round.json"), encoding="utf-8").read())
        self.assertEqual(rj["events"], 2)
        self.assertEqual(rj["meta"]["session_id"], 10)
        self.assertEqual(rj["status"], "running")

    def test_phase_and_status_judge(self):
        rid = runlog.new_round(round_id="t-judge")
        runlog.set_phase("waiting_bridge", "等待 bridge")
        info = runlog.status_info(rid)
        self.assertEqual(info["phase"], "waiting_bridge")
        self.assertEqual(info["judge"], "ok")

        # 把 events 的时间全部改成 40s 前 → warn；70s 前 → stuck
        ev_path = os.path.join(self.tmp, rid, "events.jsonl")

        def shift_ts(seconds):
            lines = []
            with open(ev_path, encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    e = json.loads(ln)
                    dt = datetime.datetime.now().astimezone() - datetime.timedelta(seconds=seconds)
                    e["ts"] = dt.isoformat(timespec="milliseconds")
                    lines.append(json.dumps(e, ensure_ascii=False))
            with open(ev_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

        shift_ts(40)
        info = runlog.status_info(rid)
        self.assertEqual(info["judge"], "warn", info)
        shift_ts(70)
        info = runlog.status_info(rid)
        self.assertEqual(info["judge"], "stuck", info)
        self.assertTrue(info["judge_text"])

        # 心跳只证明 watchdog 活着，不能掩盖真正的卡点（v1.3.0 语义）
        runlog.heartbeat("waiting_bridge")
        info = runlog.status_info(rid)
        self.assertIsNotNone(info["heartbeat_age_s"])
        self.assertLess(info["heartbeat_age_s"], 5.0)
        self.assertEqual(info["judge"], "stuck")
        # 真正来了新事件才恢复 ok
        runlog.emit("mwctl", "cmd", "mwctl state 完成")
        info = runlog.status_info(rid)
        self.assertEqual(info["judge"], "ok")

    def test_agent_dead_marker_judges_stuck(self):
        # 监视窗发现 agent 不在时在轮次目录写 agent_dead → status 立刻判 stuck（不等 30s/60s）
        rid = runlog.new_round(round_id="t-dead")
        runlog.emit("mwctl", "cmd", "mwctl state 完成")
        self.assertEqual(runlog.status_info(rid)["judge"], "ok")
        with open(os.path.join(self.tmp, rid, "agent_dead"), "w", encoding="utf-8") as f:
            f.write("agent pid=1@s2 不在了 @ 12:00:00")
        info = runlog.status_info(rid)
        self.assertEqual(info["judge"], "stuck")
        self.assertIn("agent 不在", info["judge_text"])
        self.assertIn("mwctl state 完成", info["judge_text"])  # 卡在哪：带最后事件
        self.assertIn("卡住", runlog.format_status(info))
        # 轮次关闭后不再判 stuck
        os.remove(os.path.join(self.tmp, rid, "agent_dead"))
        self.assertEqual(runlog.status_info(rid)["judge"], "ok")

    def test_close_round(self):
        rid = runlog.new_round(round_id="t-close")
        runlog.emit("vdesk", "stop", "关闭子会话")
        info = runlog.close_round("closed", "normal")
        self.assertEqual(info["status"], "closed")
        self.assertEqual(info["close_reason"], "normal")
        self.assertIsNone(runlog.current_round_id())
        rd = os.path.join(self.tmp, rid)
        self.assertTrue(os.path.exists(os.path.join(rd, "timeline.html")))
        rj = json.loads(open(os.path.join(rd, "round.json"), encoding="utf-8").read())
        self.assertEqual(rj["status"], "closed")
        self.assertTrue(rj["end"])
        # index.tsv 里能看到已关闭 + 事件数
        idx = open(os.path.join(self.tmp, "index.tsv"), encoding="utf-8").read()
        row = [l for l in idx.splitlines() if l.startswith("t-close\t")]
        self.assertEqual(len(row), 1)
        self.assertIn("\tclosed\t", row[0])
        # 再 emit 应失败返回 {}
        self.assertEqual(runlog.emit("mwrc", "x", "y"), {})

    def test_bad_line_tolerance(self):
        rid = runlog.new_round(round_id="t-bad")
        path = os.path.join(self.tmp, rid, "events.jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write("{not json}\n\n")
            f.write('{"ts":"x","msg":"ok"}\n')
        evs = runlog.read_events(rid)
        self.assertGreaterEqual(len(evs), 2)
        self.assertEqual(evs[-1]["msg"], "ok")

    def test_user_hint(self):
        rid = runlog.new_round(round_id="t-hint")
        runlog.add_user_hint("已进入冰封末日世界，可以开始")
        hf = runlog.user_hint_file()
        self.assertTrue(os.path.exists(hf))
        self.assertIn("冰封末日", open(hf, encoding="utf-8").read())
        info = runlog.status_info(rid)
        self.assertIn("冰封末日", info["user_hint"])
        evs = runlog.read_events(rid)
        self.assertEqual(evs[-1]["src"], "user")
        self.assertEqual(evs[-1]["cat"], "hint")

    def test_meta_round_fallback_and_auto_id(self):
        # 无 current.txt 时 status_info 不炸
        info = runlog.status_info()
        self.assertEqual(info["judge"], "none")
        self.assertIn("无进行中", runlog.format_status(info))
        r1 = runlog.new_round(round_id=None)
        runlog.close_round()
        r2 = runlog.new_round(round_id=None)
        self.assertNotEqual(r1, r2)

    def test_multiprocess_emit(self):
        rid = runlog.new_round(round_id="t-mp")
        script = os.path.join(ROOT, "tools", "runlog.py")
        env = os.environ.copy()
        env["MWCE_RUNLOG_ROOT"] = self.tmp
        env["MWCE_ROUND_ID"] = rid
        procs = []
        for w in range(4):
            code = (
                "import sys; sys.path.insert(0, %r); import runlog\n"
                "for i in range(25): runlog.emit('mwctl', 'test', 'w%%d-%%d' %% (%d, i))\n" % (os.path.join(ROOT, "tools"), w)
            )
            procs.append(subprocess.Popen([sys.executable, "-c", code], env=env))
        for p in procs:
            self.assertEqual(p.wait(timeout=60), 0)
        evs = runlog.read_events(rid)
        self.assertEqual(len(evs), 101)  # 1 round_start + 100
        seqs = [e["seq"] for e in evs]
        self.assertEqual(seqs, list(range(1, 102)))
        # 每行都是合法 JSON，run.log 行数一致
        with open(os.path.join(self.tmp, rid, "events.jsonl"), encoding="utf-8") as f:
            lines = [l for l in f if l.strip()]
        self.assertEqual(len(lines), 101)
        for l in lines:
            json.loads(l)

    def test_cli(self):
        env = os.environ.copy()
        env["MWCE_RUNLOG_ROOT"] = self.tmp
        env["TEMP"] = self.tmp
        script = os.path.join(ROOT, "tools", "runlog.py")
        r = subprocess.run([sys.executable, script, "new-round", "--meta", '{"session_id": 7}', "--note", "单测"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, script, "emit", "--src", "mwrc", "--cat", "inject", "--msg", "中文消息",
                            "--detail", "pid=1234;ok=1", "--dur-ms", "150"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok seq=", r.stdout)
        r = subprocess.run([sys.executable, script, "status", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        info = json.loads(r.stdout)
        self.assertEqual(info["events"], 2)
        self.assertEqual(info["judge"], "ok")
        r = subprocess.run([sys.executable, script, "set-phase", "idle"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        r = subprocess.run([sys.executable, script, "close-round", "--reason", "normal"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        r = subprocess.run([sys.executable, script, "status"], capture_output=True, text=True, env=env)
        self.assertIn("无进行中的轮次", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
