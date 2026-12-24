"""What well-known Linux programs do to the system.

READ     looks at the system, changes nothing
SYSTEM   changes the system in a way that can be tried in a copy
REAL     changes hardware, the kernel or the live network, a copy cannot show it
LOOK     tells about the computer itself, the same from either side
HOST     belongs to the project or talks to something outside, stays where it is
"""
import re

READ, SYSTEM, REAL, LOOK, HOST = "read", "system", "real", "look", "host"

# Programs with one meaning, whatever the arguments.
ALWAYS = {}
ALWAYS.update(dict.fromkeys("""
    apt-cache dpkg-query apt-config journalctl ss netstat lsof ps pgrep pidof getent systemd-analyze systemd-cgls
    apt-file
""".split(), READ))
ALWAYS.update(dict.fromkeys("""
    lsb_release uname hostname lsblk blkid findmnt df free uptime lscpu lspci lsusb lshw dmidecode dmesg who w last groups
    top htop nproc smartctl nvidia-smi arch glxinfo glxheads eglinfo es2_info vulkaninfo vkcube clinfo xrandr wayland-info
""".split(), LOOK))
ALWAYS.update(dict.fromkeys("""
    apt-key add-apt-repository apt-add-repository dpkg-reconfigure update-rc.d debconf-set-selections
    dpkg-divert dpkg-statoverride useradd adduser usermod userdel deluser groupadd addgroup groupdel
    delgroup groupmod gpasswd passwd chpasswd chsh chfn chage visudo vipw vigr a2ensite a2dissite a2enmod
    a2dismod a2enconf a2disconf ufw update-ca-certificates locale-gen update-locale newaliases postmap
    iptables ip6tables iptables-restore nft netplan systemd-tmpfiles systemd-sysusers tasksel
    unattended-upgrade unattended-upgrades pg_createcluster pg_dropcluster pg_ctlcluster pg_upgradecluster
    phpenmod phpdismod update-java-alternatives setcap aptitude-curses gdebi nala
""".split(), SYSTEM))
ALWAYS.update(dict.fromkeys("""
    reboot shutdown poweroff halt umount swapon swapoff mkswap cfdisk gdisk sgdisk wipefs
    cryptsetup vgcreate vgextend vgremove pvcreate pvremove lvcreate lvextend lvremove lvresize modprobe insmod
    rmmod depmod dkms rfkill grub-install update-grub grub-mkconfig update-initramfs mkinitramfs efibootmgr
    do-release-upgrade ubuntu-drivers resize2fs tune2fs fsck e2fsck blkdiscard hdparm zpool zfs mdadm losetup
    certbot fwupdmgr chroot debootstrap kexec
""".split(), REAL))
ALWAYS.update(dict.fromkeys("""
    git gh glab docker docker-compose podman buildah nerdctl kubectl helm terraform ansible ansible-playbook ssh
    scp sftp mosh kill pkill killall claude code cursor lxc incus multipass vagrant virsh qemu-system-x86_64 adb
    npx yarn pnpm bun deno cargo rustup rustc go pytest tox nox ruff mypy eslint tsc vite jest vitest mvn gradle
    gradlew dotnet flutter dart composer bundle rake rails poetry uv uvx pipenv conda mamba pyenv nvm just tmux screen
    crontab aws gcloud az xdg-open sensible-browser notify-send xclip wl-copy
""".split(), HOST))

# Programs whose first plain argument decides. (verbs that only read, verbs a copy cannot show, the rest)
VERBS = {
    "apt": ("list show search policy changelog depends rdepends showpkg showsrc download source help", "", SYSTEM),
    "apt-get": ("changelog download source indextargets check help", "", SYSTEM),
    "aptitude": ("search show versions why why-not changelog help", "", SYSTEM),
    "apt-mark": ("showauto showmanual showhold showinstall showremove showpurge", "", SYSTEM),
    "systemctl": ("status show cat help is-active is-enabled is-failed is-system-running list-units list-unit-files "
                  "list-timers list-sockets list-jobs list-dependencies list-paths list-machines get-default "
                  "show-environment",
                  "reboot poweroff halt suspend hibernate hybrid-sleep suspend-then-hibernate kexec isolate rescue "
                  "emergency soft-reboot", SYSTEM),
    "hostnamectl": ("status", "", SYSTEM),
    "timedatectl": ("status show list-timezones timesync-status show-timesync", "set-time", SYSTEM),
    "localectl": ("status list-locales list-keymaps list-x11-keymap-models list-x11-keymap-layouts", "", SYSTEM),
    "loginctl": ("list-sessions list-users session-status user-status show-session show-user show-seat", "", REAL),
    "snap": ("list find info version services connections changes tasks known model warnings help", "", REAL),
    "flatpak": ("list search info remotes remote-ls remote-info history ps config", "", REAL),
}
# With no verb these only print something.
BARE_READS = {"apt", "apt-get", "aptitude", "systemctl", "hostnamectl", "timedatectl", "localectl", "loginctl", "snap", "flatpak"}
VERB_VALUE_OPTIONS = {
    "apt": {"-t", "-o", "-c", "-a", "--target-release", "--option", "--config-file"},
    "systemctl": {"-t", "-p", "-n", "-o", "-H", "-M", "--type", "--property", "--lines", "--output", "--state", "--host", "--machine", "--root"},
}
VERB_VALUE_OPTIONS["apt-get"] = VERB_VALUE_OPTIONS["aptitude"] = VERB_VALUE_OPTIONS["apt"]

# Programs that write to the paths they are given.
WRITERS = {"rm", "rmdir", "mv", "cp", "ln", "mkdir", "touch", "chmod", "chown", "chgrp", "install", "tee", "dd", "truncate",
           "rsync", "shred", "unlink", "mktemp", "patch", "unzip", "setfacl", "chattr", "split"}
# Programs that only look at the files they are given.
READERS = {"cat", "less", "more", "head", "tail", "grep", "egrep", "fgrep", "zgrep", "zcat", "rg", "ls", "stat", "file", "find",
           "tree", "wc", "diff", "cmp", "du", "md5sum", "sha256sum", "sha1sum", "test", "[", "[[", "readlink", "realpath",
           "namei", "lsattr", "getfacl", "awk", "gawk", "mawk", "sed", "cut", "sort", "uniq", "strings", "xxd", "od", "jq", "column",
           "nl", "tac", "bat", "batcat", "base64", "openssl", "tar"}
# Harmless plumbing that can run on either side.
NEUTRAL = {"echo", "printf", "true", "false", ":", "cd", "pwd", "sleep", "export", "set", "unset", "read", "wait", "shift", "local",
           "return", "exit", "date", "tr", "seq", "yes", "basename", "dirname", "expr", "let", "declare", "break", "continue", "trap",
           "umask", "ulimit", "shopt", "test", "[", "[[", "xargs", "break", "whoami", "id"}
LOOKUPS = {"which", "whereis", "type", "command", "hash"}
# Clients of a service that usually runs on the same computer.
LOCAL_CLIENTS = {"psql", "redis-cli", "mysql", "mariadb", "mysqladmin", "mariadb-admin", "pg_isready", "pg_lsclusters", "mongosh",
                 "valkey-cli", "rabbitmqctl", "smbclient", "varnishadm", "fail2ban-client", "memcstat", "createdb", "createuser"}
WEB_CLIENTS = {"curl", "wget", "nc", "ncat", "telnet", "ab", "http", "https", "xh", "openssl", "dig", "nslookup"}
# Programs that tell who waits on a port.
PORT_READERS = {"lsof", "ss"}
# Tools that need their project next to them, even when started with sudo.
BUILDERS = {"make", "gmake", "ninja", "cmake", "meson", "npm", "pip", "pip3", "python", "python3", "node", "perl", "ruby", "gem", "php"}
SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}

LOOPBACK = re.compile(r"(^|[/@=])(localhost|127\.\d+\.\d+\.\d+|\[::1\]|::1|0\.0\.0\.0)([:/?]|$)")


def verb(name, args):
    skip = VERB_VALUE_OPTIONS.get(name, set())
    at = 0
    while at < len(args):
        if args[at] in skip:
            at += 2
        elif args[at].startswith("-"):
            at += 1
        else:
            return args[at]
    return ""


def is_loopback(args):
    return any(LOOPBACK.search(arg) for arg in args)


def listeners(uid):
    """Ports on which programs of this user are waiting for connections."""
    ports = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as handle:
                rows = [line.split() for line in handle][1:]
        except OSError:
            continue
        ports.update(int(row[1].rsplit(":", 1)[1], 16) for row in rows if row[3] == "0A" and int(row[7]) == uid)
    return ports


def own_server(args, uid, bare=False):
    """True when a local address belongs to a program the user started, such as a development server.

    With `bare` a port alone is enough, as in `lsof -i :5173`."""
    address = r"(?:^|\D):(\d+)\b" if bare else r"(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0):(\d+)"
    found = (re.search(address, arg) for arg in args)
    ports = {int(match.group(1)) for match in found if match}
    return bool(ports and uid and ports & listeners(uid))


def effect(name, args):
    """READ, SYSTEM, REAL, HOST, or None when the name alone says nothing."""
    options = [arg for arg in args if arg.startswith("-")]
    plain = [arg for arg in args if not arg.startswith("-")]
    if name in VERBS:
        if "--user" in options and name in ("systemctl", "flatpak"):
            return HOST
        reads, real, rest = VERBS[name]
        chosen = verb(name, args)
        if not chosen:
            return READ if name in BARE_READS else rest
        if chosen in reads.split() or "--help" in options or "--version" in options:
            return READ
        return REAL if chosen in real.split() else rest
    if name in ALWAYS:
        kind = ALWAYS[name]
        if kind in (SYSTEM, REAL) and options and set(options) <= {"--help", "--version", "-h", "-V"} and not plain:
            return READ
        if name == "journalctl" and any(o.startswith(("--vacuum", "--rotate", "--flush")) for o in options):
            return SYSTEM
        if name == "journalctl" and "--user" in options:
            return HOST
        if name == "hostname" and plain:
            return SYSTEM
        if name in ("iptables", "ip6tables") and any(o in ("-L", "-S", "--list", "--list-rules") for o in options):
            return READ
        if name == "ufw" and plain[:1] in (["status"], ["show"], ["app"], ["version"]):
            return READ
        if name == "nft" and plain[:1] == ["list"]:
            return READ
        return kind
    if name.startswith("mkfs"):
        return REAL
    if name == "dpkg":
        looks = {"-l", "-L", "-s", "-S", "-c", "-I", "-p", "-C", "-V", "-W", "-X", "-x", "-f", "-e", "-h"}
        words = ("--list", "--status", "--search", "--print", "--get-sel", "--audit", "--verify", "--version", "--help",
                 "--compare", "--info", "--contents", "--field", "--assert", "--yet", "--extract", "--show")
        first = options[0] if options else "--help"
        return READ if first in looks or first.startswith(words) else SYSTEM
    if name == "service":
        return READ if "status" in plain[1:] or "--status-all" in options or not plain else SYSTEM
    if name == "update-alternatives":
        return READ if any(o in ("--list", "--display", "--query", "--get-selections") for o in options) else SYSTEM
    if name == "debconf-show":
        return READ
    if name == "postconf":
        return SYSTEM if {"-e", "-X", "-M", "-P", "-F"} & set(options) else READ
    if name == "ldconfig":
        return READ if "-p" in options else SYSTEM
    if name == "mount":
        return REAL if plain else LOOK
    if name == "sysctl":
        changes = any(o in ("-w", "--write", "-p", "--load", "--system") for o in options) or any("=" in p for p in plain)
        return REAL if changes else LOOK
    if name in ("fdisk", "sfdisk", "parted"):
        return LOOK if {"-l", "--list", "-d", "--dump"} & set(options) else REAL
    if name == "btrfs":
        return LOOK if {"show", "list", "df", "usage"} & set(plain) else REAL
    if name in ("ip", "bridge", "tc"):
        changes = {"add", "del", "delete", "set", "replace", "flush", "change", "up", "down"}
        return REAL if changes & set(plain) else LOOK
    if name in ("ifconfig", "iwconfig", "route"):
        return REAL if len(plain) > 1 else LOOK
    if name == "nmcli":
        changes = {"add", "delete", "modify", "up", "down", "connect", "disconnect", "on", "off", "reload", "edit", "import", "hostname"}
        return REAL if changes & set(plain) else LOOK
    if name == "resolvectl":
        return LOOK if not plain or plain[0] in ("status", "query", "statistics") else REAL
    if name in LOCAL_CLIENTS:
        remote = any(o.startswith(("-h", "--host")) and o not in ("--help",) for o in options) or any("://" in p or "@" in p for p in plain)
        return HOST if remote and not is_loopback(args) else READ
    if name in WEB_CLIENTS and is_loopback(args):
        return READ
    if name in LOOKUPS:
        return READ
    return None
