"""The copy's only way out: a web proxy handed to commands, never to services.

The copy has its own empty network, so a bot, mailer or sync job that starts in it
can't act twice in the real world. Commands started by the user get web access through
this proxy. It refuses the computer's own addresses and mail ports.
"""
import array
import base64
import ipaddress
import os
import socket
import subprocess
import sys
import threading
from urllib.parse import unquote, urlsplit

from .util import CLEAN_ENV, which

PORT = 48123
MAIL = {25, 465, 587, 2525}

_IN_COPY = """
import socket, sys, array
how, port = sys.argv[1], int(sys.argv[2])
out = socket.socket(fileno=0)
last = None
for host, family in (("127.0.0.1", socket.AF_INET), ("::1", socket.AF_INET6)):
    try:
        s = socket.socket(family, socket.SOCK_STREAM)
        if how == "listen":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port)); s.listen(64)
        else:
            s.settimeout(5); s.connect((host, port))
        out.sendmsg([b"ok"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [s.fileno()]))])
        sys.exit(0)
    except OSError as err:
        last = last or err
sys.exit(str(last))
"""


def socket_in(pid, how, port):
    """A socket that lives in the copy's network but is used from here."""
    ours, theirs = socket.socketpair()
    try:
        done = subprocess.run(
            [which("nsenter"), "-t", str(pid), "-n", sys.executable, "-I", "-c", _IN_COPY, how, str(port)],
            stdin=theirs, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=CLEAN_ENV, cwd="/", timeout=20)
        if done.returncode:
            raise ConnectionError(done.stderr.decode(errors="replace").strip() or "no answer")
        fds = array.array("i")
        _, extra, _, _ = ours.recvmsg(8, socket.CMSG_SPACE(4))
        for _, _, data in extra:
            fds.frombytes(data)
        return socket.socket(fileno=fds[0])
    finally:
        ours.close()
        theirs.close()


def allowed(host, port):
    """Resolve once and return addresses the copy may reach."""
    if port in MAIL:
        raise PermissionError("mail ports are closed in the copy")
    good = []
    for family, _, _, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(addr[0].split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or _is_ours(family, addr):
            continue
        good.append((family, addr))
    if not good:
        raise PermissionError("this address belongs to the computer itself")
    return good


def _is_ours(family, addr):
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.bind((addr[0], 0) + tuple(addr[2:]))
        return True
    except OSError:
        return False


class Proxy:
    def __init__(self, pid, upstream):
        self.server = socket_in(pid, "listen", PORT)
        self.upstream = upstream or {}
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        try:
            self.server.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.server.close()

    def _accept(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client):
        remote = None
        try:
            client.settimeout(60)
            head = b""
            while b"\r\n\r\n" not in head:
                piece = client.recv(65536)
                if not piece or len(head) > 1 << 18:
                    return
                head += piece
            head, body = head.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ", 2)
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                remote, through = self._open("https", host.strip("[]"), int(port))
                if through:
                    remote.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n{through}\r\n".encode("latin-1"))
                else:
                    client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                if body:
                    remote.sendall(body)
            else:
                url = urlsplit(target)
                if url.scheme != "http" or not url.hostname:
                    raise ValueError("not a web address")
                remote, through = self._open("http", url.hostname, url.port or 80)
                where = target if through else (url.path or "/") + (f"?{url.query}" if url.query else "")
                keep = [line for line in lines[1:]
                        if line.split(":")[0].lower() not in ("connection", "proxy-connection", "proxy-authorization")]
                remote.sendall(("\r\n".join([f"{method} {where} {version}", *keep, "Connection: close"])
                                + "\r\n" + (through or "") + "\r\n").encode("latin-1") + body)
            client.settimeout(None)
            remote.settimeout(None)
            back = threading.Thread(target=_pump, args=(client, remote), daemon=True)
            back.start()
            _pump(remote, client)
        except (OSError, ValueError) as err:
            code = "403 Forbidden" if isinstance(err, PermissionError) else "502 Bad Gateway"
            text = f"stunttux: {err}\n".encode()
            try:
                client.sendall(f"HTTP/1.1 {code}\r\nContent-Length: {len(text)}\r\nConnection: close\r\n\r\n".encode() + text)
            except OSError:
                pass
        finally:
            for sock in (client, remote):
                if sock:
                    sock.close()

    def _open(self, scheme, host, port):
        """Connect straight, or through the proxy this computer itself uses."""
        address = self.upstream.get(scheme)
        if address and not _skips_proxy(host, self.upstream.get("no", "")):
            if port in MAIL or host == "localhost" or host.startswith("127.") or host == "::1":
                raise PermissionError("this address is closed in the copy")
            url = urlsplit(address if "://" in address else f"http://{address}")
            extra = "Proxy-Connection: close\r\n"
            if url.username:
                pair = f"{unquote(url.username)}:{unquote(url.password or '')}"
                extra += f"Proxy-Authorization: Basic {base64.b64encode(pair.encode()).decode()}\r\n"
            return socket.create_connection((url.hostname, url.port or 3128), 30), extra
        last = None
        for family, addr in allowed(host, port):
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(30)
            try:
                sock.connect(addr)
                return sock, ""
            except OSError as err:
                sock.close()
                last = err
        raise last


def _skips_proxy(host, rules):
    for rule in (r.strip().lstrip("*").lower() for r in rules.split(",")):
        if rule and (host.lower() == rule.lstrip(".") or host.lower().endswith("." + rule.lstrip("."))):
            return True
    return False


def _pump(source, target):
    try:
        while data := source.recv(1 << 16):
            target.sendall(data)
    except OSError:
        pass
    try:
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def host_proxies(env):
    pick = lambda name: env.get(name) or env.get(name.upper()) or ""  # noqa: E731
    return {"http": pick("http_proxy"), "https": pick("https_proxy"), "no": pick("no_proxy")}


def command_env():
    address = f"http://127.0.0.1:{PORT}"
    local = "localhost,127.0.0.1,::1"
    return {"http_proxy": address, "https_proxy": address, "HTTP_PROXY": address, "HTTPS_PROXY": address,
            "no_proxy": local, "NO_PROXY": local}
