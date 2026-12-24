"""Runs the installed Claude Code against a stand-in for the model.

The real hooks, tools and permission checks fire, without an account. The
stand-in plays a fixed list of tool calls, one per answer.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def tool_results(messages):
    for message in messages:
        if isinstance(message.get("content"), list):
            for part in message["content"]:
                if part.get("type") == "tool_result":
                    yield part


def as_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or [])


class Session:
    """One run of Claude Code. `plan` holds (tool, input) pairs, closing texts, or functions returning one."""

    def __init__(self, plugin, plan, mode="default", allowed="", answer=None, env=None, cwd=None):
        self.plugin, self.plan, self.mode, self.allowed = plugin, plan, mode, allowed
        self.answer = answer or (lambda request: True)
        self.extra_env = env or {}
        self.cwd = cwd
        self.results, self.asked, self.seen, self.times = [], [], "", []
        self.output = ""

    def serve(self):
        """Starts the stand-in for the model and returns its server."""
        session = self
        turn = {"step": 0}
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])) or b"{}")
                if "/v1/messages" not in self.path or "count_tokens" in self.path:
                    return self.reply({"input_tokens": 1})
                block = {"type": "text", "text": "ok"}
                if any(tool.get("name") == "Bash" for tool in body.get("tools") or []):
                    with lock:
                        session.times.append(time.monotonic())
                        session.seen = json.dumps([body.get("system"), body["messages"]], ensure_ascii=False)
                        session.results = [(bool(p.get("is_error")), as_text(p.get("content"))) for p in tool_results(body["messages"])]
                        if turn["step"] < len(session.plan):
                            step = session.plan[turn["step"]]
                            if callable(step):
                                step = step(session)
                            if isinstance(step, str):
                                block = {"type": "text", "text": step}
                            else:
                                block = {"type": "tool_use", "id": "toolu_%d" % turn["step"], "name": step[0], "input": step[1]}
                            turn["step"] += 1
                stop = "tool_use" if block["type"] == "tool_use" else "end_turn"
                message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                           "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
                if not body.get("stream"):
                    return self.reply(dict(message, content=[block], stop_reason=stop))
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                if stop == "tool_use":
                    start, delta = dict(block, input={}), {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
                else:
                    start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
                for kind, data in (
                    ("message_start", {"message": message}),
                    ("content_block_start", {"index": 0, "content_block": start}),
                    ("content_block_delta", {"index": 0, "delta": delta}),
                    ("content_block_stop", {"index": 0}),
                    ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}),
                    ("message_stop", {}),
                ):
                    self.wfile.write(("event: %s\ndata: %s\n\n" % (kind, json.dumps(dict(data, type=kind)))).encode())

            def reply(self, data):
                raw = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def run(self, *prompts):
        server = self.serve()
        top = tempfile.mkdtemp(prefix="stunttux-claude-")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        env.update(ANTHROPIC_BASE_URL="http://127.0.0.1:%d" % server.server_port, ANTHROPIC_API_KEY="stand-in",
                   NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1", CLAUDE_CONFIG_DIR=os.path.join(top, "config"),
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", IS_SANDBOX="1", **self.extra_env)
        command = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--permission-prompt-tool", "stdio", "--permission-mode", self.mode, "--plugin-dir", self.plugin]
        if self.allowed:
            command += ["--allowedTools", self.allowed]
        child = subprocess.Popen(command, cwd=self.cwd or top, env=env, text=True, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        timer = threading.Timer(300, child.kill)
        timer.start()
        waiting = list(prompts)

        def send(data):
            child.stdin.write(json.dumps(data) + "\n")
            child.stdin.flush()

        def say(text):
            send({"type": "user", "message": {"role": "user", "content": text}})

        try:
            say(waiting.pop(0))
            for line in child.stdout:
                self.output += line
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "control_request":
                    request = event["request"]
                    self.asked.append(request)
                    yes = self.answer(request)
                    decision = {"behavior": "allow", "updatedInput": request.get("input")} if yes else {"behavior": "deny", "message": "The user said no."}
                    send({"type": "control_response", "response": {"subtype": "success", "request_id": event["request_id"], "response": decision}})
                elif event.get("type") == "result":
                    if waiting:
                        say(waiting.pop(0))
                    else:
                        child.stdin.close()
            child.wait()
        finally:
            timer.cancel()
            child.kill()
            server.shutdown()
            shutil.rmtree(top, ignore_errors=True)
        return self
