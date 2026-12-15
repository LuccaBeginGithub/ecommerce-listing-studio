"""Exchange structured work with the agent that invoked the Skill."""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event, Lock
from uuid import uuid4


def validate_result(value, schema, path="result"):
    kind = schema["type"]
    if kind == "object":
        fields = schema["properties"]
        if not isinstance(value, dict) or value.keys() != fields.keys():
            raise ValueError(f"{path}: expected fields {', '.join(fields)}")
        for name, child in fields.items():
            validate_result(value[name], child, f"{path}.{name}")
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError(f"{path}: expected an array")
        for index, item in enumerate(value):
            validate_result(item, schema["items"], f"{path}[{index}]")
    elif kind == "string" and not isinstance(value, str):
        raise ValueError(f"{path}: expected a string")


@dataclass
class Pending:
    payload: dict
    ready: Event = field(default_factory=Event)
    reply: dict | None = None


class AgentExchange:
    def __init__(self, project):
        self.project = project
        self.lock = Lock()
        self.pending = {}

    def run(self, prompt, schema, event, thread=None, images=(), *, scope=None, kind=None):
        run, item = scope
        request_id = uuid4().hex
        pending = Pending({
            "id": request_id, "run": run, "item": item,
            "kind": kind or ("image" if images else "text"),
            "prompt": prompt, "schema": schema, "images": [str(path) for path in images],
        })
        with self.lock:
            self.pending[request_id] = pending
        try:
            event("turn.started", "")
            pending.ready.wait(900)
            with self.lock:
                self.pending.pop(request_id, None)
                reply = pending.reply
            if reply is None:
                raise ValueError("等待宿主 Agent 返回结果超时，可以重试当前商品。")
            if "error" in reply:
                event("turn.failed", "")
                raise ValueError(reply["error"])
            event("turn.completed", "")
            return reply["result"], None
        finally:
            with self.lock:
                self.pending.pop(request_id, None)

    def requests(self, run):
        with self.lock:
            return [
                pending.payload for pending in self.pending.values()
                if pending.payload["run"] == run and pending.reply is None
            ]

    def respond(self, run, request_id, reply):
        with self.lock:
            pending = self.pending.get(request_id)
            if pending is None or pending.payload["run"] != run or pending.reply is not None:
                raise KeyError("这条请求已处理、已过期或不属于该任务。")
            if reply.keys() == {"result"}:
                validate_result(reply["result"], pending.payload["schema"])
            elif reply.keys() == {"error"}:
                if not isinstance(reply["error"], str) or not reply["error"].strip() or len(reply["error"]) > 1000:
                    raise ValueError("error 需要为 1–1000 字符的文本。")
            else:
                raise ValueError("回复需要包含 result 或 error。")
            pending.reply = reply
            pending.ready.set()
