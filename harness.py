"""A small agent harness: the code around the model that lets it act safely.

The model only ever *asks* to use a tool. This file decides what happens next.
"""
from dataclasses import dataclass
from typing import Callable

GREEN, RED, YELLOW, DIM, END = "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[0m"


@dataclass
class Tool:
    name: str
    description: str
    schema: dict                   # JSON Schema for the inputs
    fn: Callable[..., str]
    needs_approval: bool = False   # True = a human must say yes first


def ask_human(name: str, args: dict) -> bool:
    answer = input(f"{YELLOW}APPROVE {name} {args}? [y/N] {END}")
    return answer.strip().lower() == "y"


class Agent:
    def __init__(self, client, model, system, tools, approve=ask_human, max_steps=8):
        self.client, self.model, self.system = client, model, system
        self.tools = {t.name: t for t in tools}
        self.approve, self.max_steps = approve, max_steps
        self.messages = []         # the agent's memory of this conversation

    def run(self, user_text: str) -> str:
        """The agent loop: ask the model, run its tools, repeat until it answers."""
        self.messages.append({"role": "user", "content": user_text})
        for _ in range(self.max_steps):
            reply = self.client.messages.create(
                model=self.model, max_tokens=1024, system=self.system,
                messages=self.messages,
                tools=[{"name": t.name, "description": t.description,
                        "input_schema": t.schema} for t in self.tools.values()],
            )
            self.messages.append({"role": "assistant", "content": reply.content})

            if reply.stop_reason != "tool_use":
                return "".join(b.text for b in reply.content if b.type == "text")

            results = [self._run_tool(b) for b in reply.content if b.type == "tool_use"]
            self.messages.append({"role": "user", "content": results})

        # Close the turn so the next message still alternates user/assistant.
        stopped = "Sorry, I got stuck. A person will follow up with you."
        self.messages.append({"role": "assistant", "content": stopped})
        return stopped

    def _run_tool(self, call) -> dict:
        tool, ok = self.tools.get(call.name), False
        extra = set(call.input) - set(tool.schema["properties"]) if tool else set()
        if tool is None:
            output = f"Blocked: there is no tool named {call.name}."
        elif extra:                    # checked before a human is ever asked
            output = f"Blocked: {call.name} does not accept {', '.join(sorted(extra))}."
        elif tool.needs_approval and not self.approve(call.name, call.input):
            output = "Blocked: the shop owner said no."
        else:
            try:
                output, ok = tool.fn(**call.input), True
            except Exception as e:     # a failed tool must not crash the agent
                output = f"Error: {e}"
        color, mark = (GREEN, "OK  ") if ok else (RED, "STOP")
        print(f"{color}{mark}{END} {call.name} {DIM}{call.input}{END} -> {output}")
        return {"type": "tool_result", "tool_use_id": call.id,
                "content": output, "is_error": not ok}
