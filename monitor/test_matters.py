"""自检：事项变更推送、自动归档、开发 session 的事项 hook、动态规则到期。跑法：在 monitor/ 里 python3 -m unittest test_matters"""
import datetime as dt
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import slack_poller as poller


def load_hook(name):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / ".claude/hooks" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


matter_context = load_hook("matter_context")
matters_digest = load_hook("matters_digest")
todo_reminder = load_hook("slack_todo_reminder")

OWNER = "local_monitor"


def matter(mid, updated_at, updated_by, *log, status="active", sessions=None):
    return {"id": mid, "title": mid, "status": status, "sessions": sessions or {}, "updated_at": updated_at,
            "updated_by": updated_by, "log": [{"at": at, "by": by, "text": text} for at, by, text in log]}


class MatterChangesTest(unittest.TestCase):
    def test_first_run_only_records_where_things_stand(self):
        lines, seen = poller.matter_changes({"A": matter("A", "T1", "local_dev")}, None, OWNER)
        self.assertEqual((lines, seen), ([], {"A": "T1"}))

    def test_another_sessions_log_is_pushed_and_the_monitors_own_edit_is_not(self):
        matters = {"A": matter("A", "T2", "local_dev", ("T1", "local_dev", "旧的"), ("T2", "local_dev", "部署好了")),
                   "B": matter("B", "T2", OWNER, ("T2", OWNER, "监控自己记的"))}
        lines, seen = poller.matter_changes(matters, {"A": "T1", "B": "T1"}, OWNER)
        self.assertEqual(len(lines), 1)
        self.assertIn("部署好了", lines[0])
        self.assertNotIn("旧的", lines[0])
        self.assertEqual(seen, {"A": "T2", "B": "T2"})

    def test_a_monitor_edit_right_after_another_session_does_not_hide_its_log(self):
        matters = {"A": matter("A", "T3", OWNER, ("T2", "local_dev", "等 QA 复测"), ("T3", OWNER, "已转告 QA"))}
        lines, _ = poller.matter_changes(matters, {"A": "T1"}, OWNER)
        self.assertEqual(len(lines), 1)
        self.assertIn("等 QA 复测", lines[0])
        self.assertNotIn("已转告", lines[0])


class ArchiveMattersTest(unittest.TestCase):
    def test_done_and_idle_matters_move_to_the_archive_and_fresh_ones_stay(self):
        now = dt.datetime(2026, 12, 20, 10, 0)
        with tempfile.TemporaryDirectory() as tmp, patch.object(poller, "MATTERS_DIR", Path(tmp)):
            files = {"done-old": matter("done-old", "2026-12-17T09:00", "x", status="done"),
                     "done-new": matter("done-new", "2026-12-19T09:00", "x", status="done"),
                     "idle": matter("idle", "2026-11-30T09:00", "x"),
                     "busy": matter("busy", "2026-12-19T09:00", "x")}
            for mid, m in files.items():
                (Path(tmp) / f"{mid}.json").write_text(json.dumps(m))
            self.assertEqual(sorted(poller.archive_matters(now)), ["done-old", "idle"])
            self.assertEqual(sorted(p.stem for p in Path(tmp).glob("*.json")), ["busy", "done-new"])
            archived = json.loads((Path(tmp) / "archive/2026-11/idle.json").read_text())
            self.assertIn("自动归档", archived["log"][-1]["text"])
            self.assertTrue((Path(tmp) / "archive/2026-12/done-old.json").exists())


class MatterContextTest(unittest.TestCase):
    matters = [matter("PROJ-1", "T", "x", sessions={"local_dev": "开发"}), matter("PROJ-2", "T", "x")]

    def test_a_matter_is_related_by_session_or_by_branch_ticket(self):
        self.assertEqual([m["id"] for m in matter_context.related_matters(self.matters, "local_dev", "")], ["PROJ-1"])
        self.assertEqual([m["id"] for m in matter_context.related_matters(self.matters, "local_other", "PROJ-2")], ["PROJ-2"])
        self.assertEqual(matter_context.related_matters(self.matters, "local_other", ""), [])

    def test_first_contact_shows_only_recent_log_and_later_turns_only_what_others_wrote(self):
        m = matter("PROJ-1", "2026-12-10T10:00", "x", ("2026-11-01T10:00", "a", "老黄历"), ("2026-12-10T10:00", "b", "合了 PR"))
        context, seen = matter_context.build_context([m], {}, "local_dev", "2026-12-03T10:00")
        self.assertIn("合了 PR", context)
        self.assertNotIn("老黄历", context)

        m["log"] += [{"at": "2026-12-11T10:00", "by": "local_dev", "text": "我自己写的"},
                     {"at": "2026-12-11T11:00", "by": "local_qa", "text": "复测通过"}]
        context, seen = matter_context.build_context([m], seen, "local_dev", "2026-12-04T10:00")
        self.assertIn("复测通过", context)
        self.assertNotIn("我自己写的", context)
        self.assertEqual(matter_context.build_context([m], seen, "local_dev", "2026-12-04T10:00")[0], "")


class MattersDigestTest(unittest.TestCase):
    def test_digest_lists_active_matters_newest_first_with_who_we_wait_on(self):
        waiting = matter("PROJ-2", "2026-12-02T10:00", "x", ("2026-12-02T10:00", "x", "已部署"))
        waiting["follow_up"] = {"waiting_on": "Alice", "what": "复测"}
        digest = matters_digest.build_digest([matter("PROJ-1", "2026-12-01T10:00", "x"), waiting,
                                              matter("PROJ-3", "2026-12-03T10:00", "x", status="done")])
        lines = digest.splitlines()
        self.assertIn("2 件", lines[0])
        self.assertEqual([line.split()[1] for line in lines[1:]], ["PROJ-2", "PROJ-1"])
        self.assertIn("在等 Alice：复测", lines[1])
        self.assertIn("已部署", lines[1])

    def test_digest_line_carries_what_a_message_is_matched_by(self):
        m = matter("PROJ-1", "2026-12-01T10:00", "x", sessions={"local_dev": "后端"})
        m.update(people={"Alice": "QA"}, threads={"C1/1794968277.845879": "需求讨论"},
                 prs={"acme/app#12": "后端"})
        line = matters_digest.build_digest([m]).splitlines()[1]
        for key in ("Alice（QA）", "C1/1794968277.845879", "acme/app#12", "local_dev"):
            self.assertIn(key, line)


class RuleExpiryTest(unittest.TestCase):
    def test_expired_rules_are_split_out(self):
        live, expired = todo_reminder.split_expired("- 长期规则\n- 【到 2026-11-29 为止】on call\n- 【到 2026-12-31 为止】还有效", "2026-11-30")
        self.assertEqual(live, "- 长期规则\n- 【到 2026-12-31 为止】还有效")
        self.assertEqual(expired, ["- 【到 2026-11-29 为止】on call"])


if __name__ == "__main__":
    unittest.main()
