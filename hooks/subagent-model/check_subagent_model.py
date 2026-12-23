#!/usr/bin/env python3
# PreToolUse hook on the Agent tool: allows a subagent only when the call names a Sonnet model, in every session.
# The audit (S7) fails when a subagent transcript names another model, and the transcript can never be cleaned. So the
# call is denied at the start, where the session can still send it again. The hook does not read agent definitions: a
# call with no model is denied also when the default of its agent type could be Sonnet. A fork ignores the model
# argument. Exit 2 blocks the call and shows the reason to the agent.
import json
import sys


def block(reason: str) -> None:
    print(f"Blocked by ~/.claude/hooks/subagent-model/check_subagent_model.py: {reason}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    try:
        tool_input = json.load(sys.stdin)["tool_input"]
    except (ValueError, KeyError, TypeError, RecursionError):
        tool_input = None
    if not isinstance(tool_input, dict):
        block("the hook cannot read the input of the call, so it cannot check the model of the subagent.")
    if tool_input.get("subagent_type") == "fork":
        block(
            "a fork ignores the model argument and runs on the model of the parent session, so it fails the audit "
            'check S7 when that model is not Sonnet. Use another agent type with model: "sonnet".'
        )
    model = tool_input.get("model")
    # The same test as S7: the text "sonnet", in any letter case.
    if not isinstance(model, str) or "sonnet" not in model.lower():
        block(
            "the call names no Sonnet model, and a subagent on another model fails the audit check S7. "
            'Send the same call again with model: "sonnet".'
        )
    sys.exit(0)


if __name__ == "__main__":
    main()
