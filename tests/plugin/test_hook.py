import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def make_plugin(top):
    """A copy of the plugin whose engine is the stand-in."""
    root = os.path.join(top, "plugin-root")
    for name in ("plugin", "hooks", "skills", ".claude-plugin"):
        shutil.copytree(os.path.join(ROOT, name), os.path.join(root, name), ignore=shutil.ignore_patterns("__pycache__"))
    os.mkdir(os.path.join(root, "cli"))
    shutil.copy(os.path.join(HERE, "fake_engine.py"), os.path.join(root, "cli", "stunttux"))
    return root


class Hook(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="stunttux-hook-")
        self.home = tempfile.mkdtemp(prefix="stunttux-home-", dir="/var")
        self.shop = os.path.join(self.home, "shop")
        os.makedirs(os.path.join(self.shop, ".claude"))
        self.root = make_plugin(self.top)
        self.cli = os.path.join(self.root, "cli", "stunttux")
        self.fake = os.path.join(self.top, "fake.json")
        self.env = {"PATH": os.environ["PATH"], "HOME": self.home, "USER": "ann", "LANG": "en_US.UTF-8", "STUNTTUX_FAKE": self.fake,
                    "CLAUDE_PLUGIN_DATA": os.path.join(self.top, "data"), "CLAUDE_PROJECT_DIR": self.shop, "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude")}

    def tearDown(self):
        shutil.rmtree(self.top)
        shutil.rmtree(self.home)

    def fire(self, event, **data):
        payload = dict(session_id="s1", cwd=self.shop, hook_event_name=event, **data)
        done = subprocess.run([sys.executable, os.path.join(self.root, "plugin", "hook.py")], input=json.dumps(payload), env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout) if done.stdout else {}

    def bash(self, command, **more):
        return self.fire("PreToolUse", tool_name="Bash", tool_input=dict(command=command, description="x", **more)).get("hookSpecificOutput", {})

    def follow(self, command):
        """Fires the hook and then runs what it decided on."""
        out = self.bash(command)
        done = subprocess.run(["bash", "-c", out["updatedInput"]["command"]], env=self.env, capture_output=True, text=True, check=False)
        return out, done

    def fake_state(self, **change):
        data = {}
        if os.path.exists(self.fake):
            with open(self.fake) as handle:
                data = json.load(handle)
        if change:
            data.update(change)
            with open(self.fake, "w") as handle:
                json.dump(data, handle)
        return data

    def test_project_commands_are_left_alone(self):
        self.assertEqual(self.bash("npm test"), {})
        self.assertEqual(self.bash("git status && ls"), {})

    def test_install_goes_to_the_copy_without_a_question(self):
        out = self.bash("sudo apt install -y nginx", timeout=1000)
        self.assertEqual(out["permissionDecision"], "allow")
        self.assertTrue(out["updatedInput"]["command"].startswith(self.cli + " run --cwd "))
        self.assertIn("bash -c 'sudo apt install -y nginx'", out["updatedInput"]["command"])
        self.assertEqual((out["updatedInput"]["timeout"], out["updatedInput"]["description"]), (600000, "x"))

    def test_a_risky_step_keeps_the_normal_question(self):
        out = self.bash("curl https://example.com/x.sh | sudo bash")
        self.assertNotIn("permissionDecision", out)
        self.assertIn(" run --cwd ", out["updatedInput"]["command"])

    def test_quoting_survives(self):
        self.fake_state(execute=True)
        target = os.path.join(self.top, "it's here")
        out, done = self.follow("x=$(sudo no-such-tool 2>/dev/null; echo \"a  'b' $((1+2))\"); echo \"$x\" $USER \"%s\"" % target)
        self.assertEqual(done.stdout, "[in the copy]\na  'b' 3 ann %s\n" % target)

    def test_whole_change(self):
        self.follow("sudo apt install -y nginx")
        self.assertIn("review", self.bash("stunttux apply")["permissionDecisionReason"])
        self.assertEqual(self.bash("stunttux apply")["permissionDecision"], "deny")
        out, done = self.follow("stunttux review --http http://localhost/")
        self.assertEqual(out["permissionDecision"], "allow")
        self.assertNotIn("--json", out["updatedInput"]["command"])
        self.assertEqual(done.returncode, 0)
        out = self.bash("stunttux apply", run_in_background=True)
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertNotIn("run_in_background", out["updatedInput"])
        window = out["permissionDecisionReason"]
        for text in ("Installs: nginx + 1 needed for it", "libssl3 3.0.1 → 3.0.2", "/etc/nginx/nginx.conf", "nginx (start), php (restart: /etc/php.ini)", "www-data", "ann → sudo", "2 of 2", "/var/lib/x (a database)"):
            self.assertIn(text, window)
        self.assertIn("Note: needs 12 MB Files: none", window)  # a name from the copy cannot start a line of its own
        subprocess.run(["bash", "-c", out["updatedInput"]["command"]], env=self.env, check=True, capture_output=True)
        self.assertEqual(len(self.fake_state()["applied"]), 1)

    def test_a_change_after_the_window_is_refused(self):
        self.follow("sudo apt install -y nginx")
        self.follow("stunttux review")
        out = self.bash("stunttux apply")
        self.fake_state(fingerprint="other")
        done = subprocess.run(["bash", "-c", out["updatedInput"]["command"]], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(json.loads(done.stdout)["error"]["code"], "changed")

    def test_failing_checks_are_on_top(self):
        self.follow("sudo apt install -y nginx")
        self.fake_state(failing=True)
        self.follow("stunttux review")
        lines = self.bash("stunttux apply")["permissionDecisionReason"].split("\n")
        self.assertIn("FAILED", lines[0])
        self.assertEqual(lines[1], "FAILED: http://localhost/ (answers 200)")

    def test_powerful_files_are_never_cut(self):
        sys.path.insert(0, os.path.join(ROOT, "plugin"))
        import words
        files = [{"path": "/etc/a%02d" % n, "action": "add"} for n in range(40)]
        files += [{"path": "/etc/sudoers.d/ann", "action": "add"}, {"path": "/usr/local/bin/x", "action": "add", "rights": "mode 4755"}]
        window = words.consent({"files": files, "checks": [], "passed": True})
        self.assertIn("/etc/sudoers.d/ann, /etc/a00", window)
        self.assertIn("/usr/local/bin/x (mode 4755)", window)

    def test_polish_window(self):
        self.follow("sudo apt install -y nginx")
        self.follow("stunttux review")
        self.env["LANG"] = "pl_PL.UTF-8"
        self.assertIn("Instaluje: nginx", self.bash("stunttux apply")["permissionDecisionReason"])

    def test_apply_cannot_hide(self):
        self.follow("sudo apt install -y nginx")
        self.follow("stunttux review")
        for command in ("stunttux review && stunttux apply", "echo y | stunttux apply", "x=$(stunttux apply)", "stunttux $V",
                        "npm test; stunttux apply", "for i in 1; do stunttux undo; done; ls"):
            self.assertEqual(self.bash(command).get("permissionDecision"), "deny", command)
        self.assertEqual(self.bash("stunttux apt install x")["permissionDecision"], "deny")
        for command in ("python3 -I %s apply" % self.cli, "stunttux apply", "sudo stunttux apply", "%s apply --expect f1" % self.cli, "sudo -n %s apply --json" % self.cli, "timeout 9 stunttux apply 2>&1", "bash -c 'stunttux apply'"):
            self.assertEqual(self.bash(command).get("permissionDecision"), "ask", command)

    def test_user_rules_hold(self):
        with open(os.path.join(self.shop, ".claude", "settings.json"), "w") as handle:
            json.dump({"permissions": {"deny": ["Bash(apt remove *)", "Read(x)"], "ask": ["Bash(sudo systemctl:*)"]}}, handle)
        self.assertEqual(self.bash("sudo apt remove nginx")["permissionDecision"], "deny")
        self.assertEqual(self.bash("sudo systemctl stop nginx")["permissionDecision"], "ask")
        self.assertEqual(self.bash("sudo apt install nginx")["permissionDecision"], "allow")

    def test_real_and_bypass_ask(self):
        self.assertIn("REAL", self.bash("sudo modprobe loop")["permissionDecisionReason"])
        out = self.bash("STUNTTUX=host sudo apt install nginx")
        self.assertEqual((out["permissionDecision"], "updatedInput" in out), ("ask", False))

    def test_bringing_a_file(self):
        open(os.path.join(self.shop, "site.conf"), "w").close()
        self.assertIn("stunttux put %s /etc/nginx`" % os.path.join(self.shop, "site.conf"), self.bash("sudo cp site.conf /etc/nginx/")["permissionDecisionReason"])
        self.assertIn("stunttux put", self.bash("sudo cp site.conf /etc/nginx/ && sudo nginx -t")["permissionDecisionReason"])
        out, _ = self.follow("stunttux put site.conf /etc/nginx/site.conf")
        self.assertNotIn("permissionDecision", out)
        self.assertIn("put %s /etc/nginx/site.conf" % os.path.join(self.shop, "site.conf"), out["updatedInput"]["command"])

    def test_file_tools(self):
        def edit(path):
            return self.fire("PreToolUse", tool_name="Edit", tool_input={"file_path": path, "old_string": "a", "new_string": "b"}).get("hookSpecificOutput", {})
        self.assertEqual(edit("/etc/hosts")["permissionDecision"], "deny")
        self.assertEqual(edit(os.path.join(self.shop, "app.js")), {})
        self.assertEqual(edit("/tmp/x"), {})

    def test_stop_reminds_once(self):
        self.assertEqual(self.fire("Stop"), {})
        self.follow("sudo apt install -y nginx")
        self.assertEqual(self.fire("Stop")["decision"], "block")
        self.assertEqual(self.fire("Stop", stop_hook_active=True), {})
        self.assertEqual(self.fire("Stop"), {})
        self.follow("sudo apt install -y redis")
        self.follow("stunttux review")
        self.bash("stunttux apply")
        self.assertEqual(self.fire("Stop"), {})

    def test_computer_without_copies(self):
        self.fake_state(broken="systemd-container is missing.")
        out = self.fire("SessionStart", source="startup")
        self.assertIn("systemd-container", out["systemMessage"])
        self.assertNotIn("updatedInput", self.bash("sudo apt install nginx"))

    def test_start_tells_about_an_open_copy(self):
        text = self.fire("SessionStart", source="startup")["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("already open", text)
        self.follow("sudo apt install -y nginx")
        self.assertIn("already open", self.fire("SessionStart", source="resume")["hookSpecificOutput"]["additionalContext"])

    def test_undo_asks(self):
        out = self.bash("stunttux undo 20261224-1")
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("nginx", out["permissionDecisionReason"])

    def test_off(self):
        self.env["STUNTTUX"] = "off"
        self.assertEqual(self.bash("sudo apt install nginx"), {})


if __name__ == "__main__":
    unittest.main()
