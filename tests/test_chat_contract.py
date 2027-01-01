# -*- coding: utf-8 -*-
"""chat_contract.py 本地单测（纯标准库）。

    python tests/test_chat_contract.py -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import chat_contract as cc  # noqa: E402


class ChatContractTest(unittest.TestCase):
    def test_number_roundtrip(self):
        for v in ("0", "1", "9", "10", "211", "150", "830", "-12", "12.5", "-0.25"):
            tok = cc.encode_number(v)
            self.assertTrue(all(c in "abcdefghijkl" for c in tok), tok)
            self.assertEqual(cc.decode_number(tok), v)

    def test_encode_number_rejects_letters(self):
        with self.assertRaises(ValueError):
            cc.encode_number("12a")

    def test_build_chat_word_args_kept_raw(self):
        # moblock on/off：非数字词原样，数字才 alpha 编码
        self.assertEqual(cc.build_chat(4, "moblock", "on"), "mw e moblock on")
        self.assertEqual(cc.decode_chat("mw e moblock on"), {"seq": 4, "cmd": "moblock", "args": ["on"]})
        self.assertEqual(cc.decode_chat("mw d moblock off"), {"seq": 3, "cmd": "moblock", "args": ["off"]})
        with self.assertRaises(ValueError):
            cc.build_chat(1, "echo", "a b")

    def test_build_chat_matches_contract(self):
        self.assertEqual(cc.build_chat(1, "time", 23), "mw b time cd")
        self.assertEqual(cc.build_chat(2, "sky", 5, 150), "mw c sky f bfa")
        self.assertEqual(cc.build_chat(12, "tp", 211, 150, 830), "mw bc tp cbb bfa ida")
        self.assertEqual(cc.build_chat(3, "ping"), "mw d ping")

    def test_decode_chat_roundtrip(self):
        line = cc.build_chat(7, "tp", 211, 150, 830)
        self.assertEqual(cc.decode_chat(line), {"seq": 7, "cmd": "tp", "args": ["211", "150", "830"]})
        self.assertIsNone(cc.decode_chat("hello"))
        self.assertEqual(cc.decode_chat("mw b time"), {"seq": 1, "cmd": "time", "args": []})
        self.assertIsNone(cc.decode_chat("mw b"))

    def test_parse_rsp_ok(self):
        # 211.7->cbblh  150->bfa  830.4->idale  12->bc
        line = "[(12:00:01.123)][MWTEST] RSP b OK pos=~cbblh,bfa,idale hours=~bc daytime=true aim=none"
        p = cc.parse_line(line)
        self.assertEqual(p["kind"], "rsp")
        self.assertEqual(p["seq"], 1)
        self.assertEqual(p["status"], "OK")
        self.assertEqual(p["data"]["pos"], "211.7,150,830.4")
        self.assertEqual(p["data"]["hours"], 12)
        self.assertEqual(p["data"]["daytime"], "true")
        self.assertEqual(p["data"]["aim"], "none")

    def test_parse_rsp_err(self):
        p = cc.parse_line("[MWTEST] RSP c ERR unknown_cmd")
        self.assertEqual(p, {"kind": "rsp", "seq": 2, "status": "ERR", "data": {"msg": "unknown_cmd"}, "raw": "unknown_cmd"})

    def test_parse_event(self):
        line = "[MWTEST] EV PlayerClickBlock blockid=~baa x=~cbb y=~bfa z=~ida eventobjid=1422646183"
        p = cc.parse_line(line)
        self.assertEqual(p["kind"], "ev")
        self.assertEqual(p["event"], "PlayerClickBlock")
        self.assertEqual(p["data"]["blockid"], 100)
        self.assertEqual(p["data"]["x"], 211)
        self.assertEqual(p["data"]["z"], 830)
        self.assertEqual(p["data"]["eventobjid"], "1422646183")

    def test_parse_lines_ignores_noise(self):
        lines = ["hello", "[MWTEST] BOOT uin=1", "x [MWTEST] RSP b OK n=~b", "y"]
        out = cc.parse_lines(lines)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["data"]["n"], 1)


if __name__ == "__main__":
    unittest.main()
