"""Get a book file onto the Kindle.

Two routes:
  direct   SSH straight to the Kindle, over Wi-Fi (same network) or the USB
           cable. Instant, but only works when this computer can see it.
  mailbox  Upload to a small private mailbox on the internet. The Kindle
           polls it whenever it is awake and online, from any network, and
           files the book into Inkwell's library itself.

`auto` tries direct for a couple of seconds, then falls back to the mailbox.

Settings come from the environment, then <project>/.env:
  REKINDLE_MAILBOX_URL, REKINDLE_TOKEN   the mailbox
  KINDLE_IP, KINDLE_KEY, KINDLE_WIFI_PORT   direct Wi-Fi SSH
"""
from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
USB_IP, USB_PORT = "192.168.15.244", "2222"
KINDLE_BASE = "/mnt/us/linux/rekindle"  # where the Kindle-side scripts live
KINDLE_FILES = ROOT / "kindle"


class DeliveryError(Exception):
    pass


def _env() -> dict:
    env = {}
    for path in (ROOT / ".env", Path.home() / ".config" / "rekindle" / "env"):
        if path.is_file():
            for line in path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env.setdefault(k.strip(), v.strip().strip("'\""))
    env.update({k: v for k, v in os.environ.items() if k.startswith(("REKINDLE_", "KINDLE_"))})
    return env


def _key(env: dict) -> Path:
    return Path(env.get("KINDLE_KEY") or ROOT / "keys" / "kindle_ed25519").expanduser()


# ---------------------------------------------------------------- direct (SSH)


def _port_open(ip: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _ssh_base(env: dict) -> list[str] | None:
    """The ssh command prefix that reaches the Kindle right now, or None."""
    key = _key(env)
    if sys.platform == "win32" or not key.is_file():
        return None
    opts = ["-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
            "-o", "StrictHostKeyChecking=accept-new", "-o", "LogLevel=ERROR"]
    port = env.get("KINDLE_WIFI_PORT", "2022")
    cache = Path(env.get("KINDLE_IP_CACHE") or ROOT / ".kindle-wifi-ip")
    ips = [env.get("KINDLE_IP", "")] + ([cache.read_text().strip()] if cache.is_file() else [])
    for ip in dict.fromkeys(i for i in ips if i):
        if _port_open(ip, int(port)):
            return ["ssh", *opts, "-p", port, f"root@{ip}"]
    # The USB cable. macOS only lets root reach that link, hence sudo.
    try:
        ifaces = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        ifaces = ""
    if "inet 192.168.15." in ifaces and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
        return ["sudo", "-n", "ssh", *opts, "-p", USB_PORT, f"root@{USB_IP}"]
    return None


def _run(ssh: list[str], script: str, stdin: bytes | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run([*ssh, script], input=stdin, capture_output=True, timeout=timeout)


def install_agent(ssh: list[str], env: dict) -> str:
    """Put the Kindle-side scripts in place and (re)start the mailbox poller."""
    q = shlex.quote
    steps = [f"mkdir -p {KINDLE_BASE}/tmp"]
    for name in ("rekindle-add", "rekindle-pull"):
        body = (KINDLE_FILES / name).read_text()
        steps.append(f"cat > {KINDLE_BASE}/{name} <<'REKINDLE_EOF'\n{body}\nREKINDLE_EOF")
    url, token = env.get("REKINDLE_MAILBOX_URL", ""), env.get("REKINDLE_TOKEN", "")
    if url and token:
        conf = f"MAILBOX_URL={q(url.rstrip('/'))}\nTOKEN={q(token)}\n"
        steps.append(f"cat > {KINDLE_BASE}/rekindle.conf <<'REKINDLE_EOF'\n{conf}REKINDLE_EOF")
    # own-init runs every executable in /etc/own/rc.d at boot.
    steps.append(
        f"printf '%s\\n' '#!/bin/sh' '# rekindle: polls the article mailbox. The real script is on the userstore.' "
        f"'exec /bin/sh {KINDLE_BASE}/rekindle-pull' > /etc/own/rc.d/rekindle-pull && chmod 755 /etc/own/rc.d/rekindle-pull"
    )
    steps.append(
        "[ -f /run/rekindle-pull.pid ] && kill \"$(cat /run/rekindle-pull.pid)\" 2>/dev/null || true; "
        f"(setsid /bin/sh {KINDLE_BASE}/rekindle-pull >>/var/log/own-rc.log 2>&1 </dev/null &); sleep 1; "
        "echo agent pid $(cat /run/rekindle-pull.pid 2>/dev/null)"
    )
    r = _run(ssh, "set -e\n" + "\n".join(steps))
    if r.returncode != 0:
        raise DeliveryError(f"could not install the Kindle agent: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode().strip()


def _send_direct(ssh: list[str], env: dict, path: Path, title: str) -> str:
    q = shlex.quote
    name = path.name
    add = f"{KINDLE_BASE}/rekindle-add"
    if _run(ssh, f"test -f {add}", timeout=30).returncode != 0:
        install_agent(ssh, env)
    tmp = f"{KINDLE_BASE}/tmp/direct.$$.part"
    script = f"set -e; mkdir -p {KINDLE_BASE}/tmp; cat > {tmp}; sh {add} {tmp} {q(name)} {q(title)}"
    r = _run(ssh, script, stdin=path.read_bytes())
    if r.returncode != 0:
        raise DeliveryError(f"SSH transfer failed: {r.stderr.decode(errors='replace').strip() or r.stdout.decode().strip()}")
    via = "USB" if "sudo" in ssh[0] else "Wi-Fi"
    return f"sent   {name}  → Kindle over {via}, in Books now"


# ---------------------------------------------------------------- mailbox


def _mailbox(env: dict) -> tuple[str, dict] | None:
    url, token = env.get("REKINDLE_MAILBOX_URL", "").rstrip("/"), env.get("REKINDLE_TOKEN", "")
    if not url or not token:
        return None
    return url, {"Authorization": f"Bearer {token}", "User-Agent": "rekindle/0.1"}


def _send_mailbox(env: dict, path: Path, title: str) -> str:
    box = _mailbox(env)
    if not box:
        raise DeliveryError("no mailbox configured (set REKINDLE_MAILBOX_URL and REKINDLE_TOKEN in .env)")
    url, headers = box
    data, r, err = path.read_bytes(), None, None
    for attempt in range(4):  # a fresh deploy can answer 404/5xx from a few edge nodes for a minute
        if attempt:
            time.sleep(2 * attempt)
        try:
            r = requests.put(
                f"{url}/item?name={quote(path.name)}&title={quote(title)}",
                data=data,
                headers={**headers, "Content-Type": "application/epub+zip"},
                timeout=120,
            )
        except requests.RequestException as e:
            err = e
            continue
        if r.status_code == 200 or r.status_code in (400, 401, 413):
            break
    if r is None:
        raise DeliveryError(f"mailbox upload failed: {err}")
    if r.status_code != 200:
        raise DeliveryError(f"mailbox upload failed: HTTP {r.status_code} {r.text[:200]}")
    return f"queued {path.name}  → mailbox; the Kindle picks it up within a minute of being awake on Wi-Fi"


# ---------------------------------------------------------------- entry points


def send(path: Path, title: str, route: str = "auto") -> str:
    env = _env()
    if route in ("auto", "direct"):
        ssh = _ssh_base(env)
        if ssh:
            try:
                return _send_direct(ssh, env, path, title)
            except (DeliveryError, subprocess.SubprocessError) as e:
                if route == "direct" or not _mailbox(env):
                    raise DeliveryError(str(e)) from e
        elif route == "direct":
            raise DeliveryError("the Kindle is not reachable over Wi-Fi or USB right now")
    return _send_mailbox(env, path, title)


def setup_kindle() -> str:
    """Install or refresh the Kindle-side scripts and its mailbox settings."""
    env = _env()
    ssh = _ssh_base(env)
    if not ssh:
        raise DeliveryError("the Kindle is not reachable over Wi-Fi or USB right now (wake it, or plug it in)")
    return install_agent(ssh, env)


def status() -> str:
    env = _env()
    lines = []
    ssh = _ssh_base(env)
    if ssh:
        via = "USB" if "sudo" in ssh[0] else f"Wi-Fi ({ssh[-1].split('@')[1]})"
        r = _run(ssh, f"tail -n 5 {KINDLE_BASE}/pull.log 2>/dev/null; echo ---; ls {q_dir(env)} 2>/dev/null | tail -n 8", timeout=30)
        log, _, books = r.stdout.decode(errors="replace").partition("---")
        lines.append(f"Kindle: reachable directly over {via}")
        if log.strip():
            lines.append("  agent log:\n" + "\n".join("    " + l for l in log.strip().splitlines()))
        if books.strip():
            lines.append(f"  latest in {q_dir(env)}:\n" + "\n".join("    " + l for l in books.strip().splitlines()))
    else:
        lines.append("Kindle: not reachable directly from here (asleep, or on another network)")
    box = _mailbox(env)
    if not box:
        lines.append("Mailbox: not configured")
    else:
        url, headers = box
        try:
            d = requests.get(f"{url}/status", headers=headers, timeout=20).json()
            pending, delivered = d.get("pending", []), d.get("delivered", [])
            lines.append(f"Mailbox: {len(pending)} waiting for the Kindle")
            lines += [f"    waiting    {p.get('name')}  (since {p.get('at', '?')})" for p in pending]
            lines += [f"    delivered  {p.get('name')}  ({p.get('delivered_at', '?')})" for p in delivered[:8]]
            if d.get("last_poll"):
                lines.append(f"  Kindle last checked in: {d['last_poll']}")
            lib = d.get("library")
            if lib:
                books = lib.get("books", [])
                lines.append(f"Library: {len(books)} books on the Kindle (as it reported at {lib.get('reported_at', '?')})")
                for b in books:
                    state = "new" if b.get("progress") is None else f"{b['progress']}%"
                    lines.append(f"    {state:>4}  {b.get('title')}  [{b.get('format')}]  {b.get('folder') or '.'}/")
        except (requests.RequestException, json.JSONDecodeError) as e:
            lines.append(f"Mailbox: could not be reached ({e})")
    return "\n".join(lines)


def q_dir(env: dict) -> str:
    return shlex.quote(env.get("KINDLE_DIR", "/mnt/us/documents/Reading/Articles"))
