import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / ".claude/skills/init-slack-workspace/init_workspace.py"
spec = importlib.util.spec_from_file_location("init_workspace", SCRIPT)
init_workspace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init_workspace)


class MergeHooksTest(unittest.TestCase):
    def test_adds_only_missing_commands_and_keeps_foreign_hooks(self):
        wanted = init_workspace.build_project_hooks()
        foreign = {"type": "command", "command": "peon.sh"}
        settings = {"hooks": {"SessionStart": [{"hooks": [foreign, wanted["SessionStart"][0]["hooks"][0]]}]}}

        added = init_workspace.merge_hooks(settings, wanted)

        self.assertNotIn(f"SessionStart: {wanted['SessionStart'][0]['hooks'][0]['command']}", added)
        self.assertIn(foreign, settings["hooks"]["SessionStart"][0]["hooks"])
        self.assertEqual(settings["hooks"]["PostToolUse"][0]["matcher"], wanted["PostToolUse"][0]["matcher"])
        self.assertEqual(init_workspace.merge_hooks(settings, wanted), [])

    def test_hooks_already_in_the_shared_settings_are_not_added_again(self):
        wanted = init_workspace.build_project_hooks()
        self.assertEqual(init_workspace.merge_hooks({}, wanted, {"hooks": wanted}), [])


class PointMatterContextHookTest(unittest.TestCase):
    def test_registers_then_rewrites_a_moved_path_then_stays_put(self):
        settings = {}
        self.assertIsNotNone(init_workspace.point_matter_context_hook(settings, "python3 -I /a/.claude/hooks/matter_context.py"))
        self.assertIsNotNone(init_workspace.point_matter_context_hook(settings, "python3 -I /b/.claude/hooks/matter_context.py"))
        self.assertIsNone(init_workspace.point_matter_context_hook(settings, "python3 -I /b/.claude/hooks/matter_context.py"))
        commands = [h["command"] for g in settings["hooks"]["UserPromptSubmit"] for h in g["hooks"]]
        self.assertEqual(commands, ["python3 -I /b/.claude/hooks/matter_context.py"])


if __name__ == "__main__":
    unittest.main()
