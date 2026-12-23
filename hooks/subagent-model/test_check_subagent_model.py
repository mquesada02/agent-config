import json
import os
import subprocess
import sys
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check_subagent_model.py")
SETTINGS = os.path.join(os.path.dirname(HOOK), "..", "..", "settings.json")


def run(stdin_text):
    return subprocess.run([sys.executable, "-I", HOOK], input=stdin_text, capture_output=True, text=True)


def agent_call(**tool_input):
    return json.dumps({"tool_name": "Agent", "tool_input": {"description": "d", "prompt": "p", **tool_input}})


class CheckSubagentModelTest(unittest.TestCase):
    def assert_denied(self, stdin_text, *fragments):
        result = run(stdin_text)
        self.assertEqual(result.returncode, 2, stdin_text)
        for fragment in fragments:
            self.assertIn(fragment, result.stderr)

    def test_a_sonnet_model_is_allowed(self):
        for tool_input in ({"model": "sonnet"}, {"model": "claude-sonnet-5-6"}, {"model": "Claude-SONNET-5"},
                           {"model": "sonnet", "subagent_type": "web-fetch"}):
            with self.subTest(tool_input=tool_input):
                result = run(agent_call(**tool_input))
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")

    def test_a_call_without_a_sonnet_model_is_denied_with_the_fix(self):
        for tool_input in ({}, {"subagent_type": "web-fetch"}, {"model": ""}, {"model": None}, {"model": 5},
                           {"model": ["sonnet"]}, {"model": "opus"}, {"model": "claude-haiku-5-5"}):
            with self.subTest(tool_input=tool_input):
                self.assert_denied(agent_call(**tool_input), 'the same call again with model: "sonnet"', "S7")

    def test_a_fork_is_denied_with_its_own_reason(self):
        for tool_input in ({"subagent_type": "fork"}, {"subagent_type": "fork", "model": "sonnet"}):
            with self.subTest(tool_input=tool_input):
                self.assert_denied(agent_call(**tool_input), "ignores the model argument", "model of the parent session",
                                   "when that model is not Sonnet",
                                   'another agent type with model: "sonnet"')

    def test_input_that_cannot_be_read_is_denied(self):
        for stdin_text in ("", "not json", "[]", "{}", "[" * 100000, json.dumps({"tool_name": "Agent"}),
                           json.dumps({"tool_name": "Agent", "tool_input": None}),
                           json.dumps({"tool_name": "Agent", "tool_input": "sonnet"})):
            with self.subTest(stdin=stdin_text[:40]):
                self.assert_denied(stdin_text, "cannot read")

    def test_settings_register_the_hook_for_the_agent_tool(self):
        with open(SETTINGS, encoding="utf-8") as file:
            entries = json.load(file)["hooks"]["PreToolUse"]
        self.assertIn({"matcher": "Agent", "hooks": [{
            "type": "command", "command": "python3 -I ~/.claude/hooks/subagent-model/check_subagent_model.py",
            "timeout": 10, "onFailure": "block"}]}, entries)


if __name__ == "__main__":
    unittest.main()
