"""Background process with admin rights that looks after one copy.

It answers its owner over a private socket, so the password is asked once. It can
only act inside the copy: moving a change to the real system is a separate program
run that asks for admin rights again.
"""
import array
import json
import os
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.parse

from . import net, plan, services
from .box import Box, prepare
from .util import LIB, REVIEW, RUN, SOCK, STATUS, Fail, sh, write_json

IDLE = 12 * 3600


class Keeper:
    def __init__(self, uid, upstream):
        self.uid = uid
        self.upstream = upstream
        self.lock = threading.RLock()
        self.running = {}
        self.state = {"id": time.strftime("%Y%m%d-%H%M%S"), "started_at": time.time(), "commands": 0,
                      "reviewed": True, "actions": {}, "noise": {}, "lost": []}
        self.folder = f"{LIB}/copies/{self.state['id']}"
        self.box = Box(self.folder, upstream)
        self.last_used = time.monotonic()

    def open(self):
        shutil.rmtree(f"{LIB}/copies", ignore_errors=True)
        os.makedirs(self.folder, 0o700)
        os.chmod(f"{LIB}/copies", 0o700)
        prepare(self.folder)
        self.box.boot()
        self.settle()
        self.first = self.box.services()
        self.first_ports = self.box.ports()
        self.round = self.first
        self.state["noise"] = plan.noise(self.folder)
        self.save()

    def settle(self, limit=15):
        """Wait until services stop changing, so slow starters are not taken for changes."""
        last, end = None, time.monotonic() + limit
        while time.monotonic() < end:
            units = self.box.services()
            now = ({n: u["state"] for n, u in units.items()}, self.box.ports())
            if now == last and not any(s == "activating" for s in now[0].values()):
                return
            last = now
            time.sleep(0.6)

    def save(self):
        s = self.state
        write_json(STATUS, {"ok": True, "open": True, "id": s["id"], "started_at": s["started_at"],
                            "commands": s["commands"], "changed": s["commands"] > 0, "reviewed": s["reviewed"]},
                   uid=self.uid)

    # Requests

    def handle(self, conn):
        with conn:
            _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid not in (0, self.uid):
                return
            fds = []
            try:
                data, extra, _, _ = conn.recvmsg(1 << 20, socket.CMSG_SPACE(12))
                for _, _, raw in extra:
                    got = array.array("i")
                    got.frombytes(raw[:len(raw) - len(raw) % 4])
                    fds += got
                while not data.endswith(b"\n"):
                    piece = conn.recv(1 << 20)
                    if not piece:
                        return
                    data += piece
                ask = json.loads(data)
                self.last_used = time.monotonic()
                try:
                    answer = {"ok": True, **(getattr(self, "do_" + ask["do"])(ask, conn, fds) or {})}
                except Fail as err:
                    answer = {"ok": False, "error": err.as_dict()}
                except Exception as err:  # the owner should see the reason, not a hang
                    answer = {"ok": False, "error": {"code": "internal", "message": f"{type(err).__name__}: {err}"}}
                self.last_used = time.monotonic()
                conn.sendall(json.dumps(answer).encode() + b"\n")
            except OSError:
                pass
            finally:
                for fd in fds:
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def do_run(self, ask, conn, fds):
        with self.lock:
            if not self.box.alive():
                raise Fail("copy_died", "The copy stopped working. Throw it away and start again.")
            env = {**ask.get("env", {}), **net.command_env()}
            unit, argv = self.box.command(ask["argv"], ask.get("cwd") or "/root", env, ask.get("tty"))
            self.state["commands"] += 1
            self.state["reviewed"] = False
            self.save()
            process = self.box.spawn(argv, fds)
            self.running[unit] = process
        for fd in fds:
            os.close(fd)
        fds.clear()
        done = threading.Event()

        def watch():
            conn.settimeout(0.5)
            while not done.is_set():
                try:
                    note = conn.recv(64)
                except socket.timeout:
                    continue
                except OSError:
                    note = b""
                if not note:
                    if not done.is_set():
                        self.box.stop_unit(unit)
                    return
                self.box.resize(process)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        code = process.wait()
        done.set()
        watcher.join(2)
        conn.settimeout(None)
        self.running.pop(unit, None)
        return {"exit": code if code >= 0 else 128 - code}

    def do_put(self, ask, conn, fds):
        """Unpack a tar stream that the owner made with their own rights."""
        with self.lock:
            env = {"T": ask["dst"], "N": ask["name"]}
            script = 'if [ -d "$T" ]; then cd "$T" && exec tar -xf - --no-same-owner; fi; ' \
                     'mkdir -p "$(dirname "$T")" && d=$(mktemp -d) && tar -xf - --no-same-owner -C "$d" && ' \
                     'mv "$d/$N" "$T" && rmdir "$d"'
            _, argv = self.box.command(["/bin/sh", "-c", script], "/", env)
            process = subprocess.run(argv, stdin=fds[0], capture_output=True, text=True, cwd="/")
            self.state["commands"] += 1
            self.state["reviewed"] = False
            self.save()
            if process.returncode:
                raise Fail("put_failed", process.stderr.strip()[-500:] or "could not copy the file")

    def do_review(self, ask, conn, fds):
        with self.lock:
            checks = []
            note = lambda name, ok, detail="": checks.append(  # noqa: E731
                {"name": name, "ok": bool(ok), "detail": detail})
            if not self.box.alive():
                raise Fail("copy_died", "The copy stopped working. Throw it away and start again.")
            self.lose_home()
            now = self.box.services()
            self.state["actions"] = services.combine(self.state["actions"], services.actions(self.round, now))
            self.round = now
            draft = plan.build(self.folder, self.state)
            untouched = plan.empty(draft)
            if not ask.get("no_reboot") and not untouched:
                for unit in list(self.running):
                    self.box.stop_unit(unit)
                self.box.halt()
                try:
                    self.box.boot()
                    self.settle()
                    note("restart", True, "the copy starts again after the change")
                    self.round = self.box.services()
                except Fail as err:
                    note("restart", False, err.message)
            if self.box.alive():
                self.look(note, ask)
            self.state["units"] = {n: u for n, u in self.first.items() if services.is_up(u) and services.steady(u)
                                   and n.endswith(".service")}
            result = plan.build(self.folder, self.state)
            answer = {"id": self.state["id"], "fingerprint": result["fingerprint"],
                      "passed": all(c["ok"] for c in checks), "empty": plan.empty(result), "checks": checks,
                      **plan.public(self.folder, result)}
            self.state["reviewed"] = True
            self.save()
            write_json(f"{self.folder}/state.json", self.state)
            write_json(REVIEW, {"ok": True, **answer}, uid=self.uid)
            return answer

    def look(self, note, ask):
        todo = self.state["actions"]
        end = time.monotonic() + 15
        while True:
            now = self.box.services()
            wrong = services.problems(self.first, now, todo)
            if not wrong or time.monotonic() > end:
                break
            time.sleep(0.7)
        up = sum(1 for u in now.values() if services.is_up(u))
        note("services", not wrong, "; ".join(f"{n}: {s}" for n, s in wrong) or f"{up} running, none broke")
        stopped = [n for n, a in todo.items() if a == "stop"]
        lost = sorted(p for p in self.first_ports - self.box.ports() if p < 32768)
        if lost and not stopped:
            note("ports", False, "no longer answering: " + ", ".join(map(str, lost)))
        audit = self.box.quiet(["dpkg", "--audit"])
        health = self.box.quiet(["apt-get", "check", "-qq"])
        note("packages", not audit.stdout.strip() and health.returncode == 0,
             (audit.stdout.strip() or health.stderr.strip())[:400] or "all complete")
        for port in ask.get("ports") or []:
            note(f"port {port}", *self.until(lambda p=port: self.port(p)))
        for url in ask.get("urls") or []:
            note(url, *self.until(lambda u=url: self.page(u)))
        for text in ask.get("commands") or []:
            _, argv = self.box.command(["/bin/sh", "-c", text], "/root", net.command_env())
            try:
                done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                      errors="replace", timeout=120, cwd="/")
                out = (done.stdout + done.stderr).strip()[-400:]
                note(text, done.returncode == 0, out or f"exit code {done.returncode}")
            except subprocess.TimeoutExpired:
                note(text, False, "took longer than 2 minutes")

    @staticmethod
    def until(probe, limit=12):
        end = time.monotonic() + limit
        while True:
            ok, detail = probe()
            if ok or time.monotonic() > end:
                return ok, detail
            time.sleep(0.5)

    def port(self, port):
        try:
            net.socket_in(self.box.pid, "connect", port).close()
            return True, "answers"
        except (OSError, subprocess.SubprocessError) as err:
            return False, str(err)[-200:]

    def page(self, url):
        import http.client
        import ssl
        where = urllib.parse.urlsplit(url)
        port = where.port or (443 if where.scheme == "https" else 80)
        try:
            sock = net.socket_in(self.box.pid, "connect", port)
            sock.settimeout(10)
            if where.scheme == "https":
                context = ssl._create_unverified_context()  # own certificates are normal on a fresh server
                sock = context.wrap_socket(sock, server_hostname=where.hostname)
            web = http.client.HTTPConnection(where.hostname, port)
            web.sock = sock
            web.request("GET", (where.path or "/") + (f"?{where.query}" if where.query else ""))
            code = web.getresponse().status
            web.close()
            return code < 400, f"answers with {code}"
        except (OSError, http.client.HTTPException, subprocess.SubprocessError) as err:
            return False, str(err)[-200:]

    def lose_home(self):
        """Home folders of the copy live in memory. Name what will not be carried over."""
        found = self.box.quiet(["find", "/home", "/root", "-xdev", "-type", "f", "-not", "-path", "*/.cache/*",
                                "-not", "-name", ".*history", "-not", "-name", ".wget-hsts"]).stdout.split("\n")
        self.state["lost"] = sorted(set(self.state["lost"]) | set(filter(None, found[:50])))

    def do_freeze(self, ask, conn, fds):
        """Stop the copy so its layers hold still while the change is moved."""
        with self.lock:
            now = self.box.services() if self.box.alive() else self.round
            self.state["actions"] = services.combine(self.state["actions"], services.actions(self.round, now))
            self.round = now
            write_json(f"{self.folder}/state.json", self.state)
            return {"folder": self.folder, "since": self.state["started_at"], "reviewed": self.state["reviewed"]}

    def do_discard(self, ask, conn, fds):
        with self.lock:
            for unit in list(self.running):
                self.box.stop_unit(unit)
            self.box.halt()
            shutil.rmtree(self.folder, ignore_errors=True)
            for path in (SOCK, STATUS, REVIEW):
                if os.path.exists(path):
                    os.unlink(path)
            threading.Timer(0.3, os._exit, (0,)).start()

    def serve(self):
        if os.path.exists(SOCK):
            os.unlink(SOCK)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        server.bind(SOCK)
        os.umask(old)
        os.chown(SOCK, self.uid, -1)
        server.listen(32)
        server.settimeout(60)
        while True:
            try:
                conn, _ = server.accept()
                conn.settimeout(None)
                threading.Thread(target=self.handle, args=(conn,), daemon=True).start()
            except socket.timeout:
                if time.monotonic() - self.last_used > IDLE and not self.running:
                    self.do_discard({}, None, [])


def main(uid, upstream):
    os.makedirs(RUN, 0o755, exist_ok=True)
    for path in (STATUS, REVIEW, RUN + "/failed.json"):
        if os.path.exists(path):
            os.unlink(path)
    keeper = Keeper(uid, upstream)
    try:
        keeper.open()
    except Exception as err:
        fail = err if isinstance(err, Fail) else Fail("internal", f"{type(err).__name__}: {err}")
        write_json(RUN + "/failed.json", fail.as_dict())
        sh(["systemctl", "stop", "stunttux-copy-*"])
        shutil.rmtree(keeper.folder, ignore_errors=True)
        return 1
    keeper.serve()
    return 0
