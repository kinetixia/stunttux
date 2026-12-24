"""The copy's only way out: a web proxy handed to commands, never to services.

The copy has its own empty network, so a bot, mailer or sync job that starts in it
can't act twice in the real world. Commands started by the user get web access through
this proxy. It refuses the computer's own addresses and mail ports.
"""
import array
import base64
import http.client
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
            client.settimeout(120)
            stream = client.makefile("rb", 1 << 16)
            first = stream.readline(1 << 16).decode("latin-1").split()
            if len(first) != 3:
                return
            if first[0] != "CONNECT":
                self._plain(client, stream, first)
                return
            http.client.parse_headers(stream)
            host, _, port = first[1].rpartition(":")
            remote, through = self._open("https", host.strip("[]"), int(port))
            if through:
                remote.sendall(f"CONNECT {first[1]} HTTP/1.1\r\nHost: {first[1]}\r\n{through}\r\n".encode("latin-1"))
            else:
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            client.settimeout(0)
            try:  # bytes that arrived together with the request
                early = stream.peek(1)
            except (BlockingIOError, OSError):
                early = b""
            if early:
                remote.sendall(stream.read1(1 << 16))
            client.settimeout(None)
            remote.settimeout(None)
            threading.Thread(target=_pump, args=(client, remote), daemon=True).start()
            _pump(remote, client)
        except (OSError, ValueError, http.client.HTTPException) as err:
            _refuse(client, err)
        finally:
            for sock in (client, remote):
                if sock:
                    sock.close()

    def _plain(self, client, stream, first):
        """Ordinary http, many requests over the same line, as apt sends them."""
        link = None
        while first:
            method, target, version = first
            headers = http.client.parse_headers(stream)
            size = int(headers.get("Content-Length") or 0)
            if headers.get("Transfer-Encoding"):
                raise ValueError("this kind of upload is not supported")
            body = stream.read(size) if size else None
            url = urlsplit(target)
            if url.scheme != "http" or not url.hostname:
                raise ValueError("not a web address")
            for attempt in (0, 1):
                fresh = link is None or link[0] != url.netloc
                if fresh:
                    if link:
                        link[1].close()
                    sock, through = self._open("http", url.hostname, url.port or 80)
                    web = http.client.HTTPConnection(url.hostname, url.port or 80)
                    web.sock = sock
                    link = (url.netloc, web, through)
                _, web, through = link
                where = target if through else (url.path or "/") + (f"?{url.query}" if url.query else "")
                try:
                    web.putrequest(method, where, skip_host=True, skip_accept_encoding=True)
                    for name, value in headers.items():
                        if name.lower() not in ("connection", "proxy-connection", "proxy-authorization", "keep-alive"):
                            web.putheader(name, value)
                    for line in filter(None, through.split("\r\n")):
                        if line.startswith("Proxy-Authorization"):
                            web.putheader(*line.split(": ", 1))
                    web.endheaders(body)
                    answer = web.getresponse()
                    break
                except (OSError, http.client.HTTPException):
                    web.close()
                    link = None
                    if fresh or attempt:  # an old line may have been closed, a new one is a real error
                        raise
            stay = version == "HTTP/1.1" and headers.get("Connection", "").lower() != "close"
            out = [f"HTTP/1.1 {answer.status} {answer.reason}"]
            out += [f"{k}: {v}" for k, v in answer.getheaders()
                    if k.lower() not in ("connection", "transfer-encoding", "keep-alive", "proxy-connection")]
            empty = method == "HEAD" or answer.status in (204, 304) or answer.status < 200
            if answer.length is None and not empty:
                stay = False
            out.append("Connection: " + ("keep-alive" if stay else "close"))
            client.sendall("\r\n".join(out).encode("latin-1") + b"\r\n\r\n")
            while piece := answer.read(1 << 16):
                client.sendall(piece)
            if answer.will_close:
                web.close()
                link = None
            if not stay:
                return
            first = stream.readline(1 << 16).decode("latin-1").split()
            if len(first) != 3:
                return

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


def _refuse(client, err):
    code = "403 Forbidden" if isinstance(err, PermissionError) else "502 Bad Gateway"
    text = f"stunttux: {err}\n".encode()
    try:
        client.sendall(f"HTTP/1.1 {code}\r\nContent-Length: {len(text)}\r\nConnection: close\r\n\r\n".encode() + text)
    except OSError:
        pass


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
