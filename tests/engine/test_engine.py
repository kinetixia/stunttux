#!/usr/bin/env python3
"""Full runs on booted stand-in computers. Needs root, systemd-nspawn and a system folder:

  sudo python3 tests/engine/test_engine.py /srv/hosts/noble [test names]
"""
import concurrent.futures
import difflib
import os
import subprocess
import sys
import threading
import time
import traceback

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from host import Host  # noqa: E402

TESTS = {}
WEB = ("apt-get update -qq && apt-get install -y -qq nginx-light >/dev/null 2>&1; "
       "sed -i 's/80 default_server/8099 default_server/;s/listen \\[::\\]/#&/' /etc/nginx/sites-available/default; "
       "systemctl restart nginx; echo hello > /var/www/html/index.html")


def test(fn=None, **options):
    def add(fn):
        TESTS[fn.__name__] = (fn, options)
        return fn
    return add(fn) if fn else add


def same(before, after, note=""):
    if before != after:
        lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0))
        raise AssertionError(f"{note} differs:\n" + "\n".join(lines[:40]))


def names(review, part, key="name"):
    return {x[key] for x in review[part]}


@test
def web_server(h):
    before = h.picture()
    assert h.ask("status")["open"] is False
    done = h.inside(WEB)
    assert done.code == 0, done
    assert h.ask("status")["reviewed"] is False
    r = h.ask("review", "--http", "http://localhost:8099/", "--port", "8099", "--command", "curl -sf localhost:8099 | grep hello")
    assert r["passed"], r["checks"]
    assert {"nginx", "nginx-light"} <= names(r, "packages")
    assert {p["name"] for p in r["packages"] if p["manual"]} == {"nginx-light"}, r["packages"]
    assert {"name": "nginx.service", "action": "start", "because": None} in r["services"], r["services"]
    assert "/var/www/html/index.html" in names(r, "files", "path")
    same(before, h.picture(), "the real system while the copy was used")
    assert h.ask("review", "--cached")["fingerprint"] == r["fingerprint"]
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    assert h.sh("curl -s localhost:8099").out == "hello\n"
    needed = {p["name"] for p in r["packages"] if not p["manual"]}
    assert "nginx-common" in needed and needed <= {n.split(":")[0] for n in h.sh("apt-mark showauto").out.split()}, needed
    assert h.ask("status")["open"] is False
    assert h.tux("history").out.split()[-1] == "nginx-light", "history names what was asked for"
    u = h.ask("undo")
    assert u["ok"], u
    same(before, h.picture(), "the system after undo")


@test
def merges_with_the_users_edit(h):
    h.sh("printf 'a=1\\nb=2\\nc=3\\nd=4\\ne=5\\n' > /etc/demo.conf; echo old > /usr/local/share/note")
    before = h.picture()
    h.inside("sed -i s/a=1/a=100/ /etc/demo.conf; echo new > /usr/local/share/note")
    h.sh("sed -i s/e=5/e=500/ /etc/demo.conf")
    r = h.ask("review")
    assert h.ask("apply", "--expect", r["fingerprint"])["ok"]
    assert h.sh("cat /etc/demo.conf").out == "a=100\nb=2\nc=3\nd=4\ne=500\n"
    h.sh("sed -i s/c=3/c=300/ /etc/demo.conf")
    u = h.ask("undo")
    assert u["ok"], u
    assert h.sh("cat /etc/demo.conf /usr/local/share/note").out == "a=1\nb=2\nc=300\nd=4\ne=500\nold\n"
    h.sh("sed -i 's/=.00$/&/;s/c=300/c=3/;s/e=500/e=5/' /etc/demo.conf")
    same(before, h.picture())


@test
def restarts_what_reads_a_changed_file(h):
    assert h.sh(WEB).code == 0
    h.sh("mkdir -p /opt/app /etc/mine; echo one > /opt/app/page; echo a=1 > /etc/mine/env;"
         "printf '[Service]\nWorkingDirectory=/opt/app\nEnvironmentFile=/etc/mine/env\nExecStart=/usr/bin/python3 -m http.server 7000\n"
         "[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/own.service; systemctl enable --now -q own; sleep 1")
    start = "for u in nginx own cron; do systemctl show -P InvocationID $u; done"
    first = h.sh(start).out.split()
    assert "nginx/" in h.sh("curl -sI localhost:8099").out
    h.inside("sed -i 's/.*server_tokens .*//;s/^http {/http { server_tokens off;/' /etc/nginx/nginx.conf")
    r = h.ask("review")
    assert r["services"] == [{"name": "nginx.service", "action": "restart", "because": "/etc/nginx/nginx.conf"}], r["services"]
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    assert "Server: nginx\r" in h.exec(["curl", "-sI", "localhost:8099"]).out.replace("\n", "\r"), "the real server must use the new setting"
    second = h.sh(start).out.split()
    assert first[0] != second[0] and first[1:] == second[1:], "only nginx may restart"
    assert h.ask("undo")["ok"]
    assert "nginx/" in h.sh("curl -sI localhost:8099").out
    # code of an own service, its environment file, and a shared folder that concerns nobody
    h.inside("echo two > /opt/app/page; echo '# x' > /etc/cron.d/x; echo '# y' > /etc/logrotate.d/y")
    r = h.ask("review")
    assert [s["name"] for s in r["services"]] == ["own.service"], r["services"]
    h.ask("discard")
    h.inside("echo a=2 > /etc/mine/env")
    assert [s["because"] for s in h.ask("review")["services"]] == ["/etc/mine/env"]


@test
def refuses_conflicts(h):
    h.sh("echo a=1 > /etc/demo.conf; echo one > /usr/local/share/note; mkdir /srv/app; echo x > /srv/app/f")
    h.inside("echo a=2 > /etc/demo.conf; echo two > /usr/local/share/note; echo y > /srv/app/f; echo z > /srv/app/g")
    r = h.ask("review")
    time.sleep(1.1)
    h.sh("echo a=3 > /etc/demo.conf; echo three > /usr/local/share/note; mv /srv/app /srv/real; ln -s real /srv/app")
    before = h.picture()
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert not a["ok"] and a["error"]["code"] == "conflict", a
    assert {"/etc/demo.conf", "/usr/local/share/note", "/srv/app/f"} <= {c["path"] for c in a["error"]["conflicts"]}, a
    same(before, h.picture())
    assert h.ask("status")["open"], "the copy must survive a refusal"
    # the same for undo
    h.sh("echo a=1 > /etc/demo.conf; echo one > /usr/local/share/note; rm /srv/app; mv /srv/real /srv/app")
    h.ask("discard")
    h.inside("echo a=2 > /etc/demo.conf")
    r = h.ask("review")
    assert h.ask("apply", "--expect", r["fingerprint"])["ok"]
    h.sh("echo a=4 > /etc/demo.conf")
    u = h.ask("undo")
    assert u.get("error", {}).get("code") == "conflict", u
    assert h.sh("cat /etc/demo.conf").out == "a=4\n"


@test
def goes_back_when_the_real_system_disagrees(h):
    h.inside(WEB)
    r = h.ask("review", "--http", "http://localhost:8099/")
    assert r["passed"], r["checks"]
    h.sh("systemd-run --unit=squatter python3 -m http.server 8099")
    time.sleep(1)
    before = h.picture()
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert not a["ok"] and a["error"]["code"] == "rolled_back" and "nginx" in a["error"]["message"], a
    assert "still_wrong" not in a["error"], a
    same(before, h.picture(), "the system after a failed move")
    assert h.sh("systemctl is-active squatter cron").out.split() == ["active", "active"]
    assert h.ask("history")["changes"][-1]["state"] == "rolled_back"


@test
def full_upgrade_and_removal(h):
    before = h.picture()
    done = h.inside("sed 's/ noble / noble-updates /;s/ resolute / resolute-updates /' /etc/apt/sources.list > /etc/apt/sources.list.d/more.list;"
                    "apt-get update -qq; apt-get -y -qq upgrade >/tmp/log 2>&1 || cat /tmp/log; apt-get -y -qq remove curl >/dev/null 2>&1;"
                    "apt-get -y -qq install tree >/dev/null 2>&1; apt-mark manual gpgv >/dev/null")
    assert done.code == 0, done
    r = h.ask("review")
    assert r["passed"], r["checks"]
    actions = {p["name"]: p["action"] for p in r["packages"]}
    assert actions["curl"] == "remove" and actions["tree"] == "install", actions
    upgrades = sum(1 for a in actions.values() if a == "upgrade")
    assert upgrades > 5, actions
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    assert h.sh("which curl; which tree; dpkg --audit").out == "/usr/bin/tree\n"
    want = {p["name"]: p["to"] for p in r["packages"] if p["to"]}
    have = dict(line.split("\t") for line in h.sh("dpkg-query -W -f '${Package}\\t${Version}\\n'").out.splitlines())
    assert all(have[n] == v for n, v in want.items())
    u = h.ask("undo")
    assert u["ok"], u
    same(before, h.picture(), f"the system after undoing {upgrades} upgrades")
    assert h.sh("curl --version >/dev/null && echo fine").out == "fine\n"


@test
def accounts_files_and_deletions(h):
    h.sh("echo gone > /etc/old.conf; mkdir -p /usr/local/share/tool/sub /opt/app; echo 1 > /usr/local/share/tool/sub/a;"
         "echo 2 > /usr/local/share/tool/b; ln -s /etc/hosts /opt/app/link; echo keep > /opt/app/keep; useradd -r taken -u 990")
    before = h.picture()
    done = h.inside(
        "useradd -m -s /bin/bash -G cron robot 2>/dev/null || useradd -m -s /bin/bash robot; echo 'robot:pass' | chpasswd;"
        "groupadd crew; usermod -aG crew www-data; mkdir -p /srv/bot; echo code > /srv/bot/run.py; chown -R robot:crew /srv/bot;"
        "chmod 750 /srv/bot; chmod 4755 /srv/bot/run.py; rm /etc/old.conf; rm -r /usr/local/share/tool; mkdir /usr/local/share/tool; echo 3 > /usr/local/share/tool/c;"
        "ln -sfn /etc/passwd /opt/app/link; mv /opt/app /opt/app2; echo '* * * * * root true' > /etc/cron.d/robot;"
        "echo x > '/etc/we ird\"name'$'\\e[8m'; echo secret > /etc/key; chmod 600 /etc/key; echo lost > /home/robot/file")
    assert done.code == 0, done
    r = h.ask("review")
    assert r["passed"], r["checks"]
    assert r["users"] == ["robot"], r["users"]
    files = {f["path"]: f for f in r["files"]}
    assert files["/etc/old.conf"]["action"] == "delete"
    assert "\x1b" not in h.tux("review", "--no-reboot").out
    r = h.ask("review")
    assert "secret" not in str(r), "private content must not be shown"
    assert any(x["what"] == "/home/robot/file" for x in r["left_behind"]), r["left_behind"]
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    out = h.sh("id -Gn www-data; stat -c '%U:%G %a' /srv/bot /srv/bot/run.py; ls /usr/local/share/tool; readlink /opt/app2/link;"
               "ls -d /opt/app /etc/old.conf 2>&1 | grep -c 'No such'; cat /etc/we*; grep -c '^robot:\\$' /etc/shadow; stat -c %a /etc/key;"
               "stat -c %U /home/robot").out.splitlines()
    assert out == ["www-data crew", "robot:crew 750", "robot:crew 4755", "c", "/etc/passwd", "2", "x", "1", "600", "robot"], out
    u = h.ask("undo")
    assert u["ok"], u
    h.sh("rm -rf /home/robot")
    same(before, h.picture())


@test
def shows_everything_it_will_do(h):
    h.sh("useradd -m ann; mkdir /etc/box; echo x > /etc/box/f; echo y > /usr/local/share/old")
    before = h.picture()
    done = h.inside(
        "usermod -aG www-data,sudo ann; groupadd -r crew; chmod 777 /etc/box; echo 'ann ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/ann;"
        "chmod 440 /etc/sudoers.d/ann; cp /bin/true /usr/local/bin/t; chmod 4755 /usr/local/bin/t; mkdir /srv/empty; chown ann /usr/local/share/old;"
        "apt-mark manual gpgv >/dev/null; apt-mark auto cron >/dev/null; update-alternatives --install /usr/bin/pager pager /bin/cat 99 >/dev/null 2>&1;"
        "ln -s /tmp/evil.pem /etc/ssl/certs/evil.pem; dpkg --purge --force-depends wget tree >/dev/null 2>&1; true")
    assert done.code == 0, done
    r = h.ask("review")
    files = {f["path"]: f for f in r["files"]}
    assert {"user": "ann", "group": "sudo"} in r["members"] and {"user": "ann", "group": "www-data"} in r["members"], r["members"]
    assert r["groups"] == ["crew"]
    assert "777" in files["/etc/box"]["rights"] and "NOPASSWD" in files["/etc/sudoers.d/ann"]["diff"]
    assert "4755" in files["/usr/local/bin/t"]["rights"] and "owner ann" in files["/usr/local/share/old"]["rights"]
    assert {"/srv/empty", "/etc/alternatives/pager", "/etc/ssl/certs/evil.pem"} <= files.keys(), files.keys()
    assert {"name": "cron", "manual": False} in r["marks"], r["marks"]
    said = " ".join(r["warnings"])
    assert "group sudo" in said and "/usr/local/bin/t" in said and "/etc/sudoers.d/ann" in said, said
    text = h.tux("review", "--no-reboot").out
    for word in ("ann joins the group sudo", "new group crew", "NOPASSWD", "mode 4755", "/etc/ssl/certs/evil.pem", "cron"):
        assert word in text, (word, text)
    # compare what really happens with what was announced
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    old, new = ({line.split(" ")[0]: line for line in p.splitlines() if line.startswith("/")} for p in (before, h.picture()))
    silent = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)} - files.keys()
    silent = {p for p in silent if p not in ("/etc/passwd", "/etc/group", "/etc/shadow", "/etc/gshadow", "/etc/subuid", "/etc/subgid",
                                             "/var/lib/dpkg/alternatives/pager")}
    parents = {os.path.dirname(p) for p in files}
    assert silent <= parents, silent
    assert h.ask("undo")["ok"]
    same(before, h.picture())


@test
def survives_interruptions(h):
    before = h.picture()
    h.inside(WEB)
    r = h.ask("review")
    # the window is closed: the move goes on
    client = subprocess.Popen(h.argv(["/opt/stunttux/cli/stunttux", "apply", "--expect", r["fingerprint"]]),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(1)
    client.kill()
    client.wait()
    end = time.monotonic() + 40
    while (not h.ask("history")["changes"] or h.sh("systemctl list-units --plain --no-legend 'stunttux-move-*'").out) \
            and time.monotonic() < end:
        time.sleep(0.5)
    assert h.ask("history")["changes"][-1]["state"] == "applied"
    assert h.sh("curl -s localhost:8099").out == "hello\n"
    u = h.ask("undo")
    assert u["ok"], u
    same(before, h.picture())
    # the computer dies in the middle of installing
    h.inside(WEB)
    r = h.ask("review")
    client = subprocess.Popen(h.argv(["/opt/stunttux/cli/stunttux", "apply", "--expect", r["fingerprint"]]),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    end = time.monotonic() + 40
    while not h.sh("ls /etc/nginx/nginx.conf* 2>/dev/null").out and time.monotonic() < end:
        time.sleep(0.05)
    assert h.ask("undo")["error"]["code"] == "busy"
    h.sh("systemctl kill -s KILL 'stunttux-*'; sleep 1")
    client.wait()
    assert before != h.picture(), "the test was too late to interrupt anything"
    assert h.sh("/usr/sbin/policy-rc.d nginx start; echo $?").out == "0\n", "services must be able to start again"
    assert h.tux("run", "--json", "--", "true").err.count("interrupted") == 1
    u = h.ask("undo")
    assert u["ok"], u
    left = h.sh("dpkg --audit; ls /usr/sbin/policy-rc.d /run/stunttux/moving 2>/dev/null").out
    assert left == "", left
    same(before, h.picture())
    assert h.inside("echo works").out == "works\n"


@test
def finds_what_broke(h):
    h.sh("printf '[Service]\\nExecStart=/usr/bin/python3 -m http.server 7000 -d /etc/demo\\n[Install]\\nWantedBy=multi-user.target\\n' "
         "> /etc/systemd/system/mine.service; mkdir /etc/demo; systemctl enable --now -q mine; sleep 1")
    h.inside("sed -i 's/ExecStart=.*/ExecStart=\\/bin\\/false/' /etc/systemd/system/mine.service; systemctl daemon-reload; systemctl restart mine")
    r = h.ask("review")
    bad = {c["name"]: c["detail"] for c in r["checks"] if not c["ok"]}
    assert not r["passed"] and "mine.service" in bad["services"] and "7000" in bad["ports"], r["checks"]
    h.ask("discard")
    # started by hand but not enabled: gone after the next restart
    h.inside("printf '[Service]\\nExecStart=/bin/sleep 9999\\n[Install]\\nWantedBy=multi-user.target\\n' > /etc/systemd/system/later.service;"
             "systemctl daemon-reload; systemctl start later")
    r = h.ask("review", "--no-reboot")
    assert r["passed"], r["checks"]
    r = h.ask("review")
    assert not r["passed"] and "later.service" in str(r["checks"]), r["checks"]
    r = h.ask("review", "--port", "4444", "--command", "false", "--http", "http://localhost:4444/")
    assert {c["name"] for c in r["checks"] if not c["ok"]} >= {"port 4444", "false", "http://localhost:4444/"}
    h.ask("discard")
    assert h.sh("curl -so /dev/null -w '%{http_code}' localhost:7000").out == "200"


@test
def stays_isolated(h):
    h.sh("echo private > /root/secret; mkdir /home/me; echo private > /home/me/secret; systemd-run --unit=door python3 -m http.server 6001")
    out = h.inside("cat /root/secret /home/me/secret 2>&1 | grep -c 'No such'; hostname; ls /var/lib/stunttux;"
                   "timeout 4 bash -c 'echo > /dev/tcp/127.0.0.1/6001' 2>/dev/null && echo reached;"
                   "curl -s -o /dev/null -w '%{http_code}\\n' --noproxy '' http://127.0.0.1:6001/;"
                   "curl -s -o /dev/null -w '%{http_code}\\n' http://archive.ubuntu.com/ubuntu/dists/noble/Release;"
                   "env -u http_proxy timeout 5 curl -s http://archive.ubuntu.com/ || echo no direct way out;"
                   "curl -s -p -o /dev/null -w '%{http_connect}\\n' http://example.com:25/;"
                   "mknod /tmp/disk b 254 0 2>&1 | grep -c permitted; ls /dev | grep -c '^[sv]d'").out.splitlines()
    assert out[0] == "2" and "reached" not in out, out
    assert out[2:] == ["403", "200", "no direct way out", "403", "1", "0"], out
    h.ask("discard")
    assert "private" in h.sh("cat /root/secret").out
    left = h.sh("sleep 1; ls /var/lib/stunttux/copies; mount | grep -c stunttux; systemctl list-units --all --plain --no-legend 'stunttux*'; ls -A /run/stunttux").out.split()
    assert left == ["1"], left  # the one mount is this test's own code folder


@test
def other_people_and_rights(h):
    h.sh("useradd -m ann; useradd -m bob; echo 'ann ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/ann; echo hi > /home/ann/f; chmod 700 /home/ann; echo r > /root/only")
    assert h.ask("doctor", user="bob")["ok"]
    r = h.ask("start", user="bob")
    assert r["error"]["code"] == "needs_root", r
    assert h.tux("run", "--", "true", user="bob").code == 125
    assert h.inside("id -u; touch /etc/x", user="ann").out == "0\n"
    assert h.ask("status", user="ann")["open"]
    assert h.ask("review", user="bob")["error"]["code"] == "not_yours"
    assert h.ask("put", "/home/ann/f", "/srv/deep/er/file", user="ann")["ok"]
    assert h.ask("put", "/root/only", "/srv/x", user="ann")["error"]["code"] == "unreadable"
    assert h.inside("cat /srv/deep/er/file; sudo -u www-data id -un; exit 3", user="ann").out == "hi\nwww-data\n"
    r = h.ask("review", user="ann")
    assert h.ask("review", "--cached", user="ann")["fingerprint"] == r["fingerprint"]
    h.inside("touch /etc/y", user="ann")
    assert h.ask("review", "--cached", user="ann")["error"]["code"] == "not_reviewed"
    assert h.ask("apply", user="ann")["error"]["code"] == "not_reviewed"
    a = h.ask("apply", "--expect", r["fingerprint"], user="ann")
    assert a["error"]["code"] == "changed", a
    r = h.ask("review", user="ann")
    assert h.ask("apply", "--expect", r["fingerprint"], user="ann")["ok"]
    assert len(h.ask("history", user="ann")["changes"]) == 1
    assert h.sh("cat /srv/deep/er/file; ls /etc/x /etc/y").out == "hi\n/etc/x\n/etc/y\n"
    assert h.ask("undo", user="ann")["ok"]
    assert h.sh("ls /srv/deep /etc/x 2>/dev/null").out == ""


@test
def commands_behave(h):
    assert h.inside("cat; echo err >&2; exit 42", stdin="in\n").__dict__ == {"code": 42, "out": "in\n", "err": "err\n"}
    odd = ["$HOME", "%h", "a b", "", "'\"\\", "ż→\n"]
    out = h.tux("run", "--", "python3", "-c", "import sys; print(ascii(sys.argv[1:]))", *odd).out
    assert out.strip() == ascii(odd), out
    assert h.tux("run", "--cwd", "/usr/share", "--", "pwd").out == "/usr/share\n"
    assert h.tux("run", "--", "no-such-thing").code == 127
    big = h.tux("run", "--", "seq", "300000").out
    assert big.count("\n") == 300000
    client = subprocess.Popen(h.argv(["/opt/stunttux/cli/stunttux", "run", "--", "sleep", "777"]),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    assert h.sh("pgrep -fx 'sleep 777'").out
    h.sh("pkill -f 'stunttux run -- sleep 777'")
    client.wait(5)
    time.sleep(2.5)
    assert not h.sh("pgrep -fx 'sleep 777'").out, "an abandoned command must not keep running"
    started = time.monotonic()
    for _ in range(10):
        h.ask("status")
    assert (time.monotonic() - started) / 10 < 0.2
    assert h.ask("apply")["error"]["code"] == "not_reviewed"
    h.ask("review")
    assert h.ask("apply")["error"]["code"] == "nothing"
    h.sh("systemctl kill -s KILL 'stunttux-copy-*'; sleep 1")
    assert h.ask("review")["error"]["code"] == "copy_died"
    assert h.ask("discard")["ok"] and h.inside("echo back").out == "back\n"


@test(binds=("/var", "/srv"))
def separate_partitions(h):
    assert h.sh("awk '$5==\"/var\"' /proc/self/mountinfo").out
    before = h.picture()
    h.inside(WEB + "; echo data > /srv/file")
    r = h.ask("review", "--http", "http://localhost:8099/")
    assert r["passed"], r["checks"]
    assert {"/srv/file", "/var/www/html/index.html"} <= names(r, "files", "path"), r["files"]
    a = h.ask("apply", "--expect", r["fingerprint"])
    assert a["ok"], a
    assert h.sh("curl -s localhost:8099; cat /srv/file").out == "hello\ndata\n"
    assert h.ask("undo")["ok"]
    same(before, h.picture())


@test
def by_hand_in_a_terminal(h):
    h.sh("/opt/stunttux/cli/stunttux install")
    script = ("import pty,os,sys,time,select\n"
              "pid,fd=pty.fork()\n"
              "if pid==0: os.execvp('stunttux',['stunttux',*sys.argv[1:]])\n"
              "out=b''; steps=[(b'# ',b'echo from-shell > /etc/hand; tty\\n'),(b'# ',b'exit\\n'),(b'later] ',b'y\\n')]\n"
              "seen=0\n"
              "end=time.time()+60\n"
              "while time.time()<end:\n"
              "  r,_,_=select.select([fd],[],[],1)\n"
              "  if r:\n"
              "    try: out+=os.read(fd,4096)\n"
              "    except OSError: break\n"
              "  if steps and steps[0][0] in out[seen:] and not r: seen=len(out); os.write(fd,steps.pop(0)[1])\n"
              "print(out.decode(errors='replace')); sys.exit(os.waitpid(pid,0)[1]>>8)\n")
    done = h.exec(["python3", "-c", script])
    assert "/dev/pts/" in done.out and "Done, the change is on your real system" in done.out, done
    assert h.sh("cat /etc/hand").out == "from-shell\n"
    assert h.sh("LANG=pl_PL.UTF-8 stunttux status").out == "Żadna kopia nie jest otwarta.\n"
    polish = h.sh("LANG=pl_PL.UTF-8 stunttux review 2>&1").err + h.sh("LANG=pl_PL.UTF-8 stunttux undo no-such 2>&1").out
    assert "Nie ma przeniesionej zmiany" in polish, polish
    done = h.sh("LANG=pl_PL.UTF-8 stunttux try -- touch /etc/two 2>&1; stunttux discard")
    assert "kopia uruchamia się ponownie po zmianie" in done.out and "none broke" not in done.out, done
    done = h.sh("stunttux touch /etc/one 2>&1")
    assert "/etc/one" in done.out and "stays open" in done.out, done
    assert "stunttux" not in h.sh("(stunttux discard; stunttux uninstall) >/dev/null; which stunttux; ls /usr/local/lib").out


def main():
    source, wanted = sys.argv[1], sys.argv[2:] or list(TESTS)
    failed, lock = [], threading.Lock()

    def one(name):
        fn, options = TESTS[name]
        started, host = time.monotonic(), None
        try:
            host = Host(f"{os.path.basename(source)}-{name.replace('_', '')[:14]}", source, **options)
            fn(host)
            problem = None
        except Exception:
            problem = traceback.format_exc()
        finally:
            if host:
                host.close()
        with lock:
            print(f"{'FAIL' if problem else 'ok  '} {name} ({time.monotonic() - started:.0f} s)", flush=True)
            if problem:
                failed.append(name)
                print(problem, flush=True)

    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "4"))) as pool:
        list(pool.map(one, wanted))
    print(f"{len(wanted) - len(failed)} of {len(wanted)} passed on {os.path.basename(source)}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
