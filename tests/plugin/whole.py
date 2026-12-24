#!/usr/bin/env python3
"""The real Claude Code, the real plugin and the real engine on booted stand-in computers. Only the model is played.

  sudo python3 tests/plugin/whole.py /srv/hosts/noble [scenario names]

See tests/engine/host.py for how to make the system folder.
"""
import concurrent.futures
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "engine")]
PLUGIN = os.path.dirname(os.path.dirname(HERE))


def bash(command):
    return ("Bash", {"command": command, "description": "Step"})


def undo_last(session):
    return bash("stunttux undo " + re.findall(r"\d{8}-\d{6}\S*", session.results[-1][1])[-1])


INSTALL = [
    bash("sudo apt-get update -qq && sudo apt-get install -y nginx-light"),
    # Some test kernels have no IPv6, and nginx refuses to start there with its usual settings.
    bash("sudo sed -i '/listen \\[::\\]/d' /etc/nginx/sites-available/default && sudo nginx -t && sudo systemctl restart nginx"),
]
PAGE = bash("stunttux put ~/shop/index.html /var/www/html/index.html")
REVIEW = bash("stunttux review --http http://localhost/ --command 'nginx -t'")
APPLY = bash("stunttux apply")
LOOK = bash("curl -s http://localhost/ || echo nothing answers")


def change(told, host):
    results = told["results"]
    assert "stunttux put /home/ann/shop/index.html /var/www/html/index.html" in results[2][1], results[2]
    assert "hello from the shop" in results[4][1], results[4]
    assert "index.html" in results[5][1] and "\nann" in results[5][1], results[5]
    assert "not been reviewed" in results[6][1], results[6]
    assert len(told["asked"]) == 2 and "Installs: " in told["asked"][0] and "nginx-light" in told["asked"][0], told["asked"]
    assert "ann → www-data" in told["asked"][0], told["asked"]
    assert "hello from the shop" in results[9][1] and "www-data" in results[9][1], results[9]
    assert "nothing answers" in results[12][1], results[12]


def refused(told, host):
    assert len(told["asked"]) == 1, told["asked"]
    assert "nothing answers" in host.sh("curl -s http://localhost/ || echo nothing answers").out
    assert host.ask("status", user="ann")["open"] is False


def broken(told, host):
    assert "NIE DZIAŁA" in told["asked"][0], told["asked"]
    assert told["asked"][0].split("\n")[0].startswith("stunttux: w kopii"), told["asked"]


def no_password(told, host):
    assert "Admin rights are needed" in told["results"][0][1], told["results"]
    assert not told["asked"]


SCENARIOS = {
    # name: (steps, system language, answer to the window, may use sudo without a password, check)
    "change": ([INSTALL[0], INSTALL[1], bash("sudo cp ~/shop/index.html /var/www/html/index.html"), PAGE,
                bash("sudo usermod -aG www-data $USER; sleep 1; curl -s http://localhost/"), bash("ls ~/shop; whoami"), APPLY, REVIEW, APPLY,
                bash("curl -s http://localhost/; systemctl is-active nginx; id -nG ann"), bash("stunttux history"), undo_last, LOOK],
               "en_US.UTF-8", True, True, change),
    "refused": ([*INSTALL, REVIEW, APPLY, bash("stunttux discard")], "en_US.UTF-8", False, True, refused),
    "broken": ([INSTALL[0], bash("echo 'nonsense;' | sudo tee -a /etc/nginx/nginx.conf"), REVIEW, APPLY], "pl_PL.UTF-8", False, True, broken),
    "no_password": ([bash("sudo apt-get install -y nginx-light")], "en_US.UTF-8", False, False, no_password),
}


def inside(name):
    from fake_claude import Session
    steps, language, yes, _, _ = SCENARIOS[name]
    os.makedirs(os.path.expanduser("~/shop"), exist_ok=True)
    with open(os.path.expanduser("~/shop/index.html"), "w") as page:
        page.write("hello from the shop\n")

    def answer(request):
        return yes or not str(request.get("decision_reason", "")).startswith("stunttux")

    session = Session(PLUGIN, [*steps, "Done.", "Done."], allowed="Bash", answer=answer, env={"LANG": language, "LC_ALL": ""},
                      cwd=os.path.expanduser("~/shop")).run("Install a web server")
    print(json.dumps({"results": session.results, "asked": [r.get("decision_reason") or json.dumps(r.get("input")) for r in session.asked],
                      "times": [round(b - a, 1) for a, b in zip(session.times, session.times[1:])], "tail": session.output[-1500:]}))


def play(name, source):
    from host import Host
    out = ["", "=== %s ===" % name]
    host = Host("claude-" + name.replace("_", "-"), source)
    try:
        shutil.copy(os.path.realpath(shutil.which("claude")), host.root + "/usr/local/bin/claude")
        host.sh("useradd -m -s /bin/bash ann" + ("; echo 'ann ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/ann" if SCENARIOS[name][3] else ""))
        before = host.picture()
        done = host.exec(["python3", "/opt/stunttux/tests/plugin/whole.py", "--inside", name], user="ann", timeout=400)
        try:
            told = json.loads(done.out)
        except ValueError:
            return False, "\n".join([*out, "no answer: %r" % done])
        for step, (result, seconds) in enumerate(zip(told["results"], told["times"])):
            out.append("%2d  %5.1f s  %s\n      %s" % (step + 1, seconds, "ERROR" if result[0] else "", result[1].strip()[-1500:].replace("\n", "\n      ")))
        out += ["--- window ---\n" + question for question in told["asked"]]
        try:
            SCENARIOS[name][4](told, host)
            left = sorted(set(before.split("\n")) ^ set(host.picture().split("\n")))
            assert not left, "the real system is different at the end: %s" % left[:20]
        except (AssertionError, IndexError) as problem:
            return False, "\n".join([*out, "FAILED: %r" % problem, told["tail"][-600:]])
        return True, "\n".join([*out, "ok, and the real system is exactly as before"])
    finally:
        host.close()


def main(source, *names):
    names = names or list(SCENARIOS)
    with concurrent.futures.ProcessPoolExecutor(4) as pool:
        results = list(pool.map(play, names, [source] * len(names)))
    for _, text in results:
        print(text)
    print("\n%d of %d scenarios passed" % (sum(ok for ok, _ in results), len(results)))
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(inside(sys.argv[2]) if sys.argv[1] == "--inside" else main(*sys.argv[1:]))
