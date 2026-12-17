"""A single run owns a child process. Deadlines apply only while waiting for the game."""

import json
import queue
import subprocess
import threading
from collections import deque
from contextlib import contextmanager


def validate(frame, picks):
    if (not isinstance(picks, list)
            or not frame["min"] <= len(picks) <= frame["max"]
            or any(type(i) is not int or not 0 <= i < len(frame["choices"]) for i in picks)
            or len(set(picks)) != len(picks)):
        raise ValueError("请按要求选择，不可重复或越界 / Invalid selection")
    return picks


def parse(frame, raw):
    value = raw.strip().lower()
    if frame.get("kind") == "sphere" and not value.isdecimal():
        tool = "Small" if value.startswith("s ") else "Big"
        cell = value.removeprefix("s ").removeprefix("b ").strip().upper()
        for i, option in enumerate(frame["choices"]):
            if option["key"] == tool and option["name"] == cell:
                return [i]
        raise ValueError("请选择未揭开的坐标，如 F6 或 s F6 / Choose a covered cell")
    if value in ("s", "skip"):
        return validate(frame, [])
    if value in ("e", "leave"):
        op = "end" if value == "e" else "leave"
        for i, option in enumerate(frame["choices"]):
            if option["op"] == op:
                return validate(frame, [i])
        raise ValueError("当前无法执行 / Not available")
    parts = value.replace("，", ",").split(",")
    if not all(item.strip().isdecimal() for item in parts):
        raise ValueError("请输入编号，如 1 或 1,3 / Use choice numbers")
    return validate(frame, [int(item) - 1 for item in parts])


class Connection:
    def __init__(self, process, timeout):
        self.process = process
        self.timeout = timeout
        self.messages = queue.Queue()
        self.last_lines = deque(maxlen=8)
        self.threads = []
        for fn in (self._diagnostics, self._receive):
            thread = threading.Thread(target=fn, daemon=True)
            thread.start()
            self.threads.append(thread)

    def _diagnostics(self):
        for line in self.process.stderr:
            self.last_lines.append(line.strip()[:500])

    def _receive(self):
        try:
            for line in self.process.stdout:
                self.messages.put(line)
        finally:
            self.messages.put(None)

    def read(self):
        try:
            line = self.messages.get(timeout=self.timeout)
        except queue.Empty:
            raise RuntimeError(f"Engine timeout ({self.timeout}s). " + " ".join(self.last_lines.copy())) from None
        if line is None:
            code = self.process.poll()
            info = " ".join(self.last_lines.copy()) or "请尝试 uv run -m spirepilot doctor 检查环境"
            raise RuntimeError(f"Engine EOF (exit {code}). {info}")
        frame = json.loads(line)
        if frame["kind"] == "error":
            raise RuntimeError(frame["message"])
        if frame["kind"] == "invalid":
            raise RuntimeError(f"Rejected reply for decision {frame['id']}")
        return frame

    def answer(self, frame, picks):
        reply = {"id": frame["id"], "pick": validate(frame, picks)}
        self.process.stdin.write(json.dumps(reply) + "\n")
        self.process.stdin.flush()

    def cancel(self):
        """Wake a blocked reader. The context manager owns child shutdown."""
        self.messages.put(None)

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        for thread in self.threads:
            thread.join(timeout=1)
        self.process.stdout.close()
        self.process.stderr.close()


@contextmanager
def connect(install, host, seed, hero, ascension, language, timeout=30):
    command = [*install.command(host), seed, hero, str(ascension),
               "zhs" if language == "zh" else "eng", str(install.pack)]
    child = subprocess.Popen(command, env=install.environment(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf8", errors="replace")
    connection = Connection(child, timeout)
    try:
        yield connection
    finally:
        connection.close()
