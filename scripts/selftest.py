#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xws 自测：离线单元测试，加 --online 跑只读 smoke。

    python selftest.py
    python selftest.py --online

离线测试不需要 OpenCode server；在线 smoke 只做 doctor/list/dry-run，
不会创建会话或发送 prompt。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
XWS_PATH = HERE / "xws.py"

spec = importlib.util.spec_from_file_location("xws", XWS_PATH)
xws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xws)

ONLINE = False


def make_msg(mid: str, typ: str, text: str | None, created: int,
             part_type: str = "text") -> dict:
    content = [{"type": part_type, "text": text}] if text is not None else []
    return {"id": mid, "type": typ, "time": {"created": created}, "content": content}


class FakeApi:
    def __init__(self, messages):
        self.messages = messages

    def req(self, method, path, body=None, timeout=30):
        if "/message" in path:
            reverse = "order=desc" in path
            data = sorted(self.messages,
                          key=lambda m: (m.get("time") or {}).get("created", 0),
                          reverse=reverse)
            return 200, {"data": data}
        return 404, "not found"


class TestScoring(unittest.TestCase):
    def test_grams_handles_windows_paths(self):
        g = xws.grams(r"D:\Works\Lightnovel")
        self.assertIn("lightnovel", g)
        self.assertIn("works", g)

    def test_score_matches_title_and_directory(self):
        s, matched = xws.score("lightnovel 翻译", "翻译器 bug 修复",
                               "侧重 bug 修复", r"D:\Works\Lightnovel",
                               xws.now_ms())
        self.assertGreater(s, 6)
        self.assertTrue(matched)

    def test_stop_grams_do_not_force_match(self):
        s, matched = xws.score("完全不存在的关键词XYZ", "UDP 校园网测量",
                               "存在明确矛盾，关键规格需要修正",
                               r"D:\Works\Competition", xws.now_ms())
        self.assertLess(s, 10)
        self.assertFalse(matched)


class TestBusy(unittest.TestCase):
    def test_busy_when_busy_after_idle(self):
        self.assertTrue(xws.is_busy({"time": {"busy": 20, "idle": 10}}))

    def test_idle_when_idle_after_busy(self):
        self.assertFalse(xws.is_busy({"time": {"busy": 10, "idle": 20}}))

    def test_never_started(self):
        self.assertFalse(xws.is_busy({"time": {}}))


class TestPrompt(unittest.TestCase):
    def test_prompt_contains_contract(self):
        text = xws.prompt_text("xws-test-1", "问题是什么？", r"D:\Works\A",
                               "ses_src", "背景摘要", 800, 0)
        self.assertTrue(text.startswith("XWS-REQ: xws-test-1"))
        self.assertIn("问题是什么？", text)
        self.assertIn("背景摘要", text)
        self.assertIn("禁止递归咨询", text)
        self.assertIn("总长度不超过 800 字", text)


class TestExtract(unittest.TestCase):
    SENT = 100_000
    RID = "xws-test-1"

    def run_extract(self, messages, before_ids=None, sent_at=None, prompt_msg_id=None):
        return xws.extract_reply(FakeApi(messages), "ses_x",
                                 sent_at or self.SENT, self.RID,
                                 before_ids or set(),
                                 prompt_msg_id=prompt_msg_id)

    def test_marker_match(self):
        result = self.run_extract([
            make_msg("m_new", "assistant",
                     "XWS-REQ: xws-test-1\n结论：OK", 100_001),
        ])
        self.assertTrue(result["marker_seen"])
        self.assertIn("结论：OK", result["text"])

    def test_other_marker_is_mismatch(self):
        with self.assertRaises(xws.XwsError) as ctx:
            self.run_extract([
                make_msg("m_new", "assistant",
                         "XWS-REQ: xws-other-2\n结论：别的请求", 100_001),
            ])
        self.assertEqual(ctx.exception.code, "RESULT_MISMATCH")

    def test_missing_marker_degrades(self):
        result = self.run_extract([
            make_msg("m_new", "assistant", "没有标记的回答", 100_001),
        ])
        self.assertFalse(result["marker_seen"])
        self.assertTrue(result["marker_missing"])
        self.assertEqual(result["text"], "没有标记的回答")

    def test_reasoning_is_not_visible_answer(self):
        with self.assertRaises(xws.XwsError) as ctx:
            self.run_extract([
                make_msg("m_new", "assistant", "internal", 100_001,
                         part_type="reasoning"),
            ])
        self.assertEqual(ctx.exception.code, "RESULT_NOT_FOUND")

    def test_final_other_marker_is_mismatch(self):
        with self.assertRaises(xws.XwsError) as ctx:
            self.run_extract([
                make_msg("m_own", "assistant",
                         "XWS-REQ: xws-test-1\n结论：本次", 100_001),
                make_msg("m_other", "assistant",
                         "XWS-REQ: xws-other-2\n结论：别的", 100_002),
            ])
        self.assertEqual(ctx.exception.code, "RESULT_MISMATCH")

    def test_marked_opening_then_unmarked_final(self):
        result = self.run_extract([
            make_msg("m_open", "assistant",
                     "XWS-REQ: xws-test-1\n我先查一下。", 100_001),
            make_msg("m_final", "assistant", "最终答案：OK", 100_002),
        ])
        self.assertEqual(result["text"], "最终答案：OK")
        self.assertFalse(result["marker_seen"])
        self.assertTrue(result["marker_missing"])
        self.assertFalse(result["mixed_markers"])

    def test_prompt_anchor_skips_older_assistant(self):
        result = self.run_extract([
            make_msg("m_old", "assistant",
                     "XWS-REQ: xws-test-1\n旧回答", 100_001),
            make_msg("m_prompt", "user", "本次问题", 100_002),
            make_msg("m_new", "assistant",
                     "XWS-REQ: xws-test-1\n新回答", 100_003),
        ], prompt_msg_id="m_prompt")
        self.assertEqual(result["text"], "XWS-REQ: xws-test-1\n新回答")
        self.assertTrue(result["marker_seen"])

    def test_before_ids_are_excluded(self):
        with self.assertRaises(xws.XwsError) as ctx:
            self.run_extract([
                make_msg("m_old", "assistant",
                         "XWS-REQ: xws-test-1\n旧回答", 100_001),
            ], before_ids={"m_old"})
        self.assertEqual(ctx.exception.code, "RESULT_NOT_FOUND")

    def test_old_timestamp_is_excluded(self):
        with self.assertRaises(xws.XwsError) as ctx:
            self.run_extract([
                make_msg("m_old", "assistant", "旧回答", 90_000),
            ])
        self.assertEqual(ctx.exception.code, "RESULT_NOT_FOUND")


class TestGcAggregation(unittest.TestCase):
    def test_false_record_does_not_override_true(self):
        records = [
            {"target_session": "ses_a", "created_session": True, "started_at": 10},
            {"target_session": "ses_a", "created_session": False, "started_at": 20},
        ]
        agg = xws.aggregate_created_sessions(records)
        self.assertIn("ses_a", agg)
        self.assertTrue(agg["ses_a"]["created_session"])
        self.assertEqual(agg["ses_a"]["started_at"], 10)

    def test_no_created_record_is_ignored(self):
        agg = xws.aggregate_created_sessions([
            {"target_session": "ses_a", "created_session": False, "started_at": 10},
        ])
        self.assertEqual(agg, {})

    def test_last_active_uses_session_updated(self):
        self.assertEqual(
            xws.gc_last_active({"started_at": 10}, {"time": {"updated": 100}}),
            100,
        )
        self.assertEqual(
            xws.gc_last_active({"started_at": 200}, {"time": {"updated": 100}}),
            200,
        )

    def test_final_record_wins_tie_over_send_started(self):
        records = [
            {"target_session": "ses_a", "created_session": True,
             "started_at": 10, "code": "SEND_STARTED"},
            {"target_session": "ses_a", "created_session": True,
             "started_at": 10, "code": "OK"},
        ]
        agg = xws.aggregate_created_sessions(records)
        self.assertEqual(agg["ses_a"]["code"], "OK")


class TestValidateArgs(unittest.TestCase):
    def test_reject_zero_limit(self):
        args = argparse.Namespace(cmd="list", limit=0, scan_limit=200)
        with self.assertRaises(xws.XwsError) as ctx:
            xws.validate_args(args)
        self.assertEqual(ctx.exception.code, "PROMPT_REJECTED")

    def test_reject_negative_days(self):
        args = argparse.Namespace(cmd="gc", days=-1)
        with self.assertRaises(xws.XwsError) as ctx:
            xws.validate_args(args)
        self.assertEqual(ctx.exception.code, "PROMPT_REJECTED")

    def test_accept_normal(self):
        xws.validate_args(argparse.Namespace(cmd="list", limit=8, scan_limit=200))


class TestLock(unittest.TestCase):
    def setUp(self):
        self.sid = f"ses_selftest_{os.getpid()}_{int(time.time() * 1000)}"

    def tearDown(self):
        try:
            xws.SessionLock(self.sid, "cleanup").path.unlink()
        except Exception:
            pass

    def test_acquire_release_reacquire(self):
        lock = xws.SessionLock(self.sid, "req-1").acquire()
        lock.release()
        lock2 = xws.SessionLock(self.sid, "req-2").acquire()
        lock2.release()

    def test_cross_process_exclusion_and_abandoned(self):
        child_code = (
            "import importlib.util,time;"
            f"spec=importlib.util.spec_from_file_location('xws',{json.dumps(str(XWS_PATH))});"
            "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);"
            f"l=m.SessionLock({json.dumps(self.sid)},'child').acquire();"
            "print('LOCKED',flush=True);time.sleep(30)"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", child_code],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        try:
            line = proc.stdout.readline().strip()
            if line != "LOCKED":
                self.fail("child failed: " + proc.stderr.read()[:500])
            with self.assertRaises(xws.XwsError) as ctx:
                xws.SessionLock(self.sid, "parent").acquire()
            self.assertEqual(ctx.exception.code, "SESSION_LOCKED")
            proc.terminate()
            proc.wait(timeout=10)
            time.sleep(0.5)
            lock = xws.SessionLock(self.sid, "parent").acquire()
            lock.release()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


class TestSafety(unittest.TestCase):
    def test_safe_sid_rejects_path_traversal(self):
        for bad in ("../x", r"..\x", "C:/x", "ses/x", ""):
            with self.assertRaises(xws.XwsError):
                xws.safe_sid(bad)

    def test_safe_sid_accepts_normal(self):
        self.assertEqual(xws.safe_sid("ses_abc-123"), "ses_abc-123")

    def test_sanitize_terminal_removes_esc(self):
        out = xws.sanitize_terminal("a\x1b[31mb\r\nc\x1b]0;x\x07")
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\r", out)
        self.assertIn("a[31mb", out)


class SeqApi:
    def __init__(self, seq):
        self.seq = list(seq)
        self.i = 0

    def req(self, method, path, body=None, timeout=30):
        item = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return 200, {"data": item}


class TestWait(unittest.TestCase):
    def test_wait_until_idle_ignores_local_clock(self):
        api = SeqApi([
            {"id": "ses_x", "time": {"busy": 1, "idle": 0}},
            {"id": "ses_x", "time": {"busy": 1, "idle": 2}},
        ])
        start = time.time()
        last = xws.wait_for_turn(api, "ses_x", None, timeout=3)
        self.assertFalse(xws.is_busy(last))
        self.assertLess(time.time() - start, 3)

    def test_wait_after_send_requires_idle_at_or_after_sent_at(self):
        api = SeqApi([
            {"id": "ses_x", "time": {"busy": 100, "idle": 50}},
            {"id": "ses_x", "time": {"busy": 100, "idle": 200}},
        ])
        last = xws.wait_for_turn(api, "ses_x", 150, timeout=3)
        self.assertGreaterEqual(last["time"]["idle"], 150)


class TestPromptHttpError(unittest.TestCase):
    def test_status_mapping(self):
        self.assertIsNone(xws.prompt_http_error(200, {}, "ses_x"))
        cases = {
            0: "SEND_UNKNOWN",
            401: "AUTH_FAILED",
            403: "AUTH_FAILED",
            409: "SESSION_BUSY",
            404: "SESSION_NOT_FOUND",
            502: "API_ERROR",
            500: "API_ERROR",
            400: "PROMPT_REJECTED",
        }
        for status, code in cases.items():
            err = xws.prompt_http_error(status, "body", "ses_x")
            self.assertIsNotNone(err, status)
            self.assertEqual(err.code, code, status)


class TestIdempotency(unittest.TestCase):
    def test_make_prompt_msg_id(self):
        mid = xws.make_prompt_msg_id("xws-20261208-123456-abcd")
        self.assertTrue(mid.startswith("msg_"))
        self.assertNotIn("-", mid)
        self.assertLessEqual(len(mid), 80)

    def test_find_in_inbox(self):
        class InboxApi:
            def req(self, method, path, body=None, timeout=30):
                if path.endswith("/inbox"):
                    return 200, {"data": [{"id": "msg_x", "time": {"created": 1}}]}
                return 200, {"data": []}
        found = xws.find_prompt_message(InboxApi(), "ses_x", "msg_x")
        self.assertEqual(found["id"], "msg_x")

    def test_find_falls_back_to_messages(self):
        class MsgApi:
            def req(self, method, path, body=None, timeout=30):
                if path.endswith("/inbox"):
                    return 200, {"data": []}
                if "/message/" in path:
                    return 200, {"data": {"id": "msg_x", "type": "user",
                                          "time": {"created": 2}}}
                return 200, {"data": []}
        found = xws.find_prompt_message(MsgApi(), "ses_x", "msg_x")
        self.assertEqual(found["id"], "msg_x")

    def test_find_missing(self):
        class EmptyApi:
            def req(self, method, path, body=None, timeout=30):
                return 200, {"data": []}
        self.assertIsNone(xws.find_prompt_message(EmptyApi(), "ses_x", "msg_x"))


class TestHistory(unittest.TestCase):
    def test_append_and_read_roundtrip(self):
        import tempfile
        old = os.environ.get("XWS_HOME")
        with tempfile.TemporaryDirectory() as td:
            os.environ["XWS_HOME"] = td
            try:
                xws.append_history({"request_id": "r1", "started_at": 1})
                xws.append_history({"request_id": "r2", "started_at": 2})
                records = xws.read_history(limit=None)
                self.assertEqual([r["request_id"] for r in records], ["r1", "r2"])
            finally:
                if old is None:
                    os.environ.pop("XWS_HOME", None)
                else:
                    os.environ["XWS_HOME"] = old

    def test_parallel_append(self):
        import tempfile
        old = os.environ.get("XWS_HOME")
        with tempfile.TemporaryDirectory() as td:
            os.environ["XWS_HOME"] = td
            try:
                code = (
                    "import importlib.util;"
                    f"spec=importlib.util.spec_from_file_location('xws',{json.dumps(str(XWS_PATH))});"
                    "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);"
                    "[m.append_history({'request_id':str(i),'started_at':i}) for i in range(20)]"
                )
                env = {**os.environ, "XWS_HOME": td, "PYTHONIOENCODING": "utf-8"}
                procs = [subprocess.Popen([sys.executable, "-c", code], env=env,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                         for _ in range(4)]
                for p in procs:
                    p.communicate(timeout=30)
                    self.assertEqual(p.returncode, 0)
                records = xws.read_history(limit=None)
                self.assertEqual(len(records), 80)
            finally:
                if old is None:
                    os.environ.pop("XWS_HOME", None)
                else:
                    os.environ["XWS_HOME"] = old


class TestOnline(unittest.TestCase):
    def _require_online(self):
        if not ONLINE:
            self.skipTest("requires --online")

    def test_doctor(self):
        self._require_online()
        proc = subprocess.run(
            [sys.executable, str(XWS_PATH), "doctor", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])

    def test_list(self):
        self._require_online()
        proc = subprocess.run(
            [sys.executable, str(XWS_PATH), "list", "-q", "lightnovel",
             "--limit", "2", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])

    def test_dry_run(self):
        self._require_online()
        proc = subprocess.run(
            [sys.executable, str(XWS_PATH), "ask", "--dir", str(HERE.parent),
             "--question", "dry-run smoke", "--dry-run", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["dry_run"])
        self.assertIn("XWS-REQ:", data["prompt"])

    def test_prompt_idempotency(self):
        self._require_online()
        api = xws.Api()
        sess = xws.create_consult_session(
            api, str(HERE.parent), "[跨区咨询] selftest idempotency",
            "plan", {"id": "deepseek-v4.1-flash", "providerID": "opencode-go"},
            "xws-online-idem", "",
        )
        sid = sess["id"]
        mid = xws.make_prompt_msg_id("xws-online-idem")
        try:
            status, _ = api.req("POST", f"/api/session/{sid}/prompt",
                                {"id": mid, "text": "first", "resume": False})
            self.assertEqual(status, 200)
            self.assertIsNotNone(xws.find_prompt_message(api, sid, mid))

            status2, _ = api.req("POST", f"/api/session/{sid}/prompt",
                                 {"id": mid, "text": "second", "resume": False})
            self.assertEqual(status2, 200)
            status, inbox = api.req("GET", f"/api/session/{sid}/inbox")
            self.assertEqual(status, 200)
            count = sum(1 for x in (inbox.get("data") or []) if x.get("id") == mid)
            self.assertEqual(count, 1)
        finally:
            xws.delete_session(api, sid)


def main() -> int:
    global ONLINE
    parser = argparse.ArgumentParser(description="xws selftest")
    parser.add_argument("--online", action="store_true", help="额外跑只读 smoke")
    args = parser.parse_args()
    ONLINE = args.online

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for case in (TestScoring, TestBusy, TestPrompt, TestExtract,
                 TestGcAggregation, TestValidateArgs, TestLock,
                 TestSafety, TestWait, TestPromptHttpError, TestIdempotency,
                 TestHistory):
        suite.addTests(loader.loadTestsFromTestCase(case))
    if ONLINE:
        suite.addTests(loader.loadTestsFromTestCase(TestOnline))

    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
