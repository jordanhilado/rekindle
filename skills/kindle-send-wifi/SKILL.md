---
name: kindle-send-wifi
description: "Send books (EPUB/PDF/MOBI/CBZ/etc.) or any file from a Mac to a jailbroken Kindle Paperwhite 4 running Inkwell over Wi-Fi — no USB cable, no sudo. Auto-discovers the Kindle's current DHCP IP on the LAN, caches it, and scp's files into /mnt/us/documents/ where KOReader and Inkwell Books read them. Use whenever the task is getting a book, document, or file onto the Kindle wirelessly, sideloading to the Kindle, 'send this to my Kindle', 'put this book on the Paperwhite', or syncing a Books folder to the device. Also covers finding the Kindle's IP on the network and running a quick command on it over Wi-Fi. For the one-time jailbreak/Inkwell/SSH-key setup itself, or for USB (cabled) transfer, see the kindle-pw4-jailbreak skill instead."
---

# Send books to a jailbroken Kindle PW4 over Wi-Fi

Wireless sideloading to a **Kindle Paperwhite 4 running Inkwell** (Alpine Linux userspace), from a Mac.
No cable. Files land in `/mnt/us/documents/`, which both **KOReader** and **Inkwell Books** read.

> **`sudo`?** Normally no. **But if a VPN is running (Tailscale, etc.), yes** — a `utun` interface re-triggers
> macOS's scoped-routing bug and blocks *non-root* LAN sockets, so the scripts auto-fall back to `sudo -n`
> (which needs passwordless sudo — set up in the kindle-pw4-jailbreak skill). See *VPNs* below.

> Prerequisite: the Kindle is already jailbroken, running Inkwell, and your SSH public key is installed on it (that's
> the one-time **kindle-pw4-jailbreak** skill). This skill is just the day-to-day "put a book on it" part.

## Why Wi-Fi is the easy path (and USB is the hard one)

Inkwell's dropbear SSH listens on **port 2022 bound to `0.0.0.0`** — i.e. the Wi-Fi interface, not just USB.
Sending over Wi-Fi **sidesteps the entire macOS scoped-routing mess** that makes USB require root:

- **USB (`en36`)** is *not* the Mac's primary network scope, so a non-root socket gets `No route to host` — you must
  use `sudo ssh`. (That's the whole saga in the jailbreak skill.)
- **Wi-Fi (`en0`)** *is* the primary scope, so plain `ssh`/`scp` work as your normal user — **as long as no VPN is up**
  (see *VPNs* below).

Wi-Fi adds two requirements: you must **find the Kindle's IP** (DHCP can move it) and the device must be **awake and on
the same network**. The scripts handle discovery for you.

## VPNs (Tailscale, WireGuard, corporate VPN) — important

A VPN that creates a `utun` interface **re-triggers the macOS scoped-routing bug on Wi-Fi too**. The surprise is *how*:
the VPN does **not** route your LAN through the tunnel (verified — `10.0.0.0/24` stays on `en0`, no subnet routes
accepted). Instead, the second default route via `utun` makes macOS refuse **non-root** sockets to directly-connected
LAN hosts — `connect()` fails immediately with `No route to host` (a *local* EHOSTUNREACH), even though the Kindle's
ARP entry resolves fine. Source-binding (`ssh -b`, `nc -s`) does **not** fix it. **Root does** — `sudo ssh/scp` works.

So the scripts **probe direct first, then fall back to `sudo -n`** automatically. Net effect:

| State | What the scripts do | Needs passwordless sudo? |
|---|---|---|
| No VPN running | plain `ssh`/`scp` as you | No |
| Tailscale/VPN up | auto `sudo -n ssh`/`scp` | **Yes** (already set up for USB) |

You can **leave Tailscale on** and keep reaching your tailnet projects — sending to the Kindle still works, it just
goes through `sudo` under the hood. (If you ever remove passwordless sudo, either turn the VPN off while sending, or
run the script under `sudo` yourself.)

## Quick start

The skill ships three scripts in `scripts/` (POSIX `sh`, macOS-native tools only — `ssh`, `scp`, `nc`):

```bash
kindle-send book.epub            # send one book  → /mnt/us/documents/
kindle-send *.epub *.pdf         # send many at once
kindle-wifi 'df -h /mnt/us'      # run a root command on the Kindle over Wi-Fi
kindle-wifi 'ls /mnt/us/documents'
kindle-wifi-ip                   # just print the Kindle's current Wi-Fi IP (and cache it)
```

First run scans the subnet to locate the Kindle (~1–2 s) and **caches** the IP to
`.kindle-wifi-ip` at the top of the rekindle checkout; later runs reuse it instantly and only re-scan if it moved.

To run them by bare name, put their folder on `PATH` once (in your shell profile):
```bash
export PATH="$PATH:/path/to/rekindle/skills/kindle-send-wifi/scripts"
```
(or call them by full path). Don't symlink them one by one: `kindle-send`/`kindle-wifi` call `kindle-wifi-ip` as a
sibling, and all three find the SSH key and the IP cache from where they sit in the checkout. A copy kept somewhere
else (`~/.claude/skills/`, say) needs `KINDLE_KEY` and `KINDLE_IP_CACHE` set.

## How IP discovery works

`kindle-wifi-ip` resolves the address in this order and prints it:

1. **`$KINDLE_IP`** if you export it — trusted, no probing (use this once you set a DHCP reservation).
2. **Cached IP** (`.kindle-wifi-ip` in the checkout) — but only if it still answers *and* verifies as the Kindle.
3. **LAN scan** — probes `port 2022` across your active interface's `/24` in parallel, then confirms each hit by
   key-authenticating and checking it's an `armv7l` box with Inkwell's `/sbin/own-init`. First match wins and is cached.

Verification means it won't mistake some other SSH host for the Kindle.

## Config (environment variables)

Every script reads the same overridable env vars (defaults shown):

| Var | Default | Meaning |
|---|---|---|
| `KINDLE_KEY` | `keys/kindle_ed25519` in the checkout | SSH private key enrolled on the Kindle |
| `KINDLE_WIFI_PORT` | `2022` | Inkwell's Wi-Fi SSH port |
| `KINDLE_DOCS` | `/mnt/us/documents/` | Destination dir on the Kindle |
| `KINDLE_IP` | *(unset)* | Hard-wire the IP and skip discovery |
| `KINDLE_IP_CACHE` | `.kindle-wifi-ip` in the checkout | Where the discovered IP is cached |

## Make it rock-solid (recommended one-time setup)

DHCP can reassign the Kindle a new IP, forcing a re-scan. Two optional upgrades:

1. **DHCP reservation** — in your router, pin the Kindle's MAC to a fixed IP (find the MAC with
   `kindle-wifi 'cat /sys/class/net/wlan0/address'`). Then `export KINDLE_IP=<that-ip>` in your shell profile and
   discovery is skipped entirely.
2. **SSH alias** (so even plain `ssh kindle` / `scp … kindle:` work) — add to `~/.ssh/config`:
   ```
   Host kindle
       HostName 10.0.0.XX          # the reserved IP (or a hostname)
       User root
       Port 2022
       IdentityFile /path/to/rekindle/keys/kindle_ed25519
       IdentitiesOnly yes
       StrictHostKeyChecking accept-new
   ```
   Then: `scp mybook.epub kindle:/mnt/us/documents/`.

## Bulk / folder sync

To mirror a whole Books folder (skips unchanged files, no cable):
```bash
IP=$(kindle-wifi-ip) && rsync -av --progress \
  -e "ssh -i /path/to/rekindle/keys/kindle_ed25519 -o IdentitiesOnly=yes -p 2022" \
  ~/Documents/Books/ "root@$IP:/mnt/us/documents/"
```
`rsync` is present on both ends. Good for keeping the device in sync with a source folder.

## Troubleshooting

| Symptom | Likely cause → fix |
|---|---|
| `no IPv4 on en0 — is this Mac on Wi-Fi?` | Mac isn't on Wi-Fi, or default route is elsewhere. Join Wi-Fi; or set `KINDLE_IP`. |
| `no Kindle found on …/24` | Device asleep, Wi-Fi SSH off, or on a **different** network (guest/5GHz-vs-2.4GHz VLAN, or still only on USB). Wake it, confirm Inkwell's Wi-Fi SSH is ON, confirm same SSID/subnet as the Mac. |
| `No route to host` to the Kindle (or whole LAN) with a VPN on | macOS scoped routing + VPN `utun` (see *VPNs*). The scripts auto-fall back to `sudo -n`; if that errors with `sudo: a password is required`, you don't have passwordless sudo — set it up (jailbreak skill), or turn the VPN off while sending. |
| Transfer prompts for a **password** | The Wi-Fi SSH daemon isn't accepting your key. Ensure your pubkey is in the Kindle's `/root/.ssh/authorized_keys` (Inkwell copies it from `linux/authorized_keys` at boot). Over USB you can fix it: `kindle 'cat >> /root/.ssh/authorized_keys' < key.pub` (USB wrapper from the jailbreak skill). |
| Works, then stalls | Kindle **slept** and dropped Wi-Fi. Wake the screen and resend. Inkwell's `linux/ssh-wifi.awake` presence flag enables Wi-Fi keep-awake across boots if naps are chronic. |
| Finds the wrong host | Another SSH host is on 2022. The verifier normally filters it out; if not, set `KINDLE_IP` explicitly. |
| Slow first run | The `/24` scan opens 254 parallel probes (~1–2 s). Set a DHCP reservation + `KINDLE_IP` to skip it. |

## Notes & non-goals

- **Amazon "Send to Kindle" email does NOT work in Inkwell** — Amazon's services aren't running while booted into
  Inkwell. Wireless delivery here means SSH/scp over your LAN, not Amazon's cloud.
- **Format support is the reader's job.** `/mnt/us/documents` just holds files; KOReader opens EPUB/PDF/MOBI/CBZ/DJVU/etc.
  (To open KOReader from Inkwell's home screen, see `kindle/koreader/` in this repo.) This skill doesn't convert formats.
- **Cabled transfer / first-time setup** → use the **kindle-pw4-jailbreak** skill (USB needs `sudo ssh` on port 2222).
- Tested against: a PW4, firmware 5.18.1.1.1, Inkwell v1.2.3-pw4, key-only dropbear.
