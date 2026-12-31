---
name: kindle-pw4-jailbreak
description: "End-to-end guide to jailbreak a Kindle Paperwhite 4 (10th gen, model PQ94WIF / 'Rex' board, firmware 5.16.3–5.19.5) from a Mac and run your own software on the E-ink screen: SpiderCat jailbreak, OTA update-blocking (Jobman via KPM), installing Inkwell (Alpine Linux userspace), and getting a reliable ROOT SSH shell over USB. Use whenever a task involves jailbreaking, rooting, modding, un-bricking, or SSH-ing into a Kindle PW4 from macOS; installing Inkwell or KOReader; blocking Kindle OTA updates; or sideloading books onto a jailbroken Kindle. Its whole point is the macOS-specific gotchas that cost hours the first time — scoped-routing 'No route to host', the en36 default-route that silently kills your Mac's internet, USB-hub flakiness, SSH-tunnel banner timeouts, and device sleep dropping the link. Also triggers on 'my Kindle', 'the Paperwhite', 'Inkwell', 'SpiderCat', 'jailbreak my e-reader'."
---

# Jailbreak a Kindle Paperwhite 4 from a Mac (end-to-end)

This is a field-tested runbook for taking a **Kindle Paperwhite 4 (PW4, 10th gen, model `PQ94WIF`)** from stock →
jailbroken → update-blocked → running **Inkwell** (an Alpine Linux userspace) → with a **reliable root SSH shell from a
Mac**, so you can run your own software on the 1072×1448 E-ink screen.

> The last phase (SSH from macOS) is where everything went wrong the first time. **Read "The five Mac gotchas" before
> you touch the network** — they are counter-intuitive and you will otherwise burn hours chasing the wrong layer.

## Scope & safety (read first)

- **Model:** PW4 only (10th gen, `PQ94WIF`, i.MX6SLL "Rex" board, 512 MB RAM). Confirm via serial: characters 4–6 of
  the serial encode the device; `G000 PP…` → `0PP` = PW4. Other Kindles use different exploits — stop if it's not a PW4.
- **Firmware:** SpiderCat covers **5.16.3 – 5.19.5**. Check in `Settings → Device Info` or `system/version.txt` on the
  USB drive. If firmware is newer than the exploit supports, you cannot jailbreak yet — do **not** update to try.
- **Brick safety:** the PW4 has **secure boot with a locked bootloader**. Everything in this guide is **reversible** and
  touches only userspace. **NEVER** flash custom kernels/bootloaders or `.bin` firmware — that is the one path to a hard
  brick. Inkwell deliberately boots Amazon's own bootloader+kernel and only replaces userspace.
- **Recovery:** if the screen hangs, **hold Power ~40 s** to force-reboot. Inkwell ships install/uninstall/off/start
  scriptlets and a "boot stock once" path. Nothing here is permanent.
- Keep it **read-only / reversible** and pause before each on-device write, unless the user has said to just proceed.

## The five Mac gotchas (the whole reason this skill exists)

| # | Symptom | Real cause | Fix |
|---|---|---|---|
| 1 | `ssh` to the Kindle → **`No route to host`**, but `sudo ssh` works | macOS **scoped routing** confines non-root sockets to the primary network service; the USB gadget iface isn't it. Root bypasses it. | **Always connect to the Kindle as root: `sudo ssh …`.** Don't fight the routing. |
| 2 | Mac **loses all internet** after network tinkering | `networksetup -setmanual … <router>` on the gadget iface (en36) creates a **competing default route**; USB-ethernet outranks Wi-Fi, so web traffic goes to the dead Kindle gateway | **Never give en36 a router.** Keep it on **DHCP**: `sudo networksetup -setdhcp "RNDIS/Ethernet Gadget 2"`. |
| 3 | Device **enumerates then goes silent** / flaky link | **USB hub** mangling the RNDIS gadget traffic | **Plug the Kindle straight into the Mac.** No hub, data-capable cable. |
| 4 | SSH tunnel (`ssh -L …`) → **"timed out during banner exchange"** | Nested SSH-in-SSH forward to the Kindle's own IP hangs | **Skip the tunnel.** With passwordless sudo, just use direct `sudo ssh` every time. |
| 5 | Link **dies after a minute** | Kindle **slept** and suspended USB. Amazon's `lipc`/`/sys/power/wake_lock`/`autosleep` are **not** usable from Inkwell's Alpine env | Keep the screen awake while actively working. Direct `sudo ssh` is resilient; reconnect if it naps. Don't over-engineer keep-awake. |

**Do NOT** waste time on: static ARP entries, IPv6 link-local, forcing CDC-ECM by deleting `usb-ids`, `ping -b/-S`
source-binding, disabling VPNs as a cure (a full-tunnel VPN like Tailscale makes non-root *worse* but is not the cause).
All of these were tried and none is the fix. **The fix is: direct cable + root SSH + en36 on DHCP.**

## Phase 0 — Pre-flight

1. **Airplane Mode ON** before anything, so no OTA update installs mid-process (`Settings → Airplane Mode`). Confirm
   Wi-Fi is off. (You'll briefly re-enable Wi-Fi *during* the jailbreak itself.)
2. Plug the Kindle into the Mac; it mounts as a FAT32 volume (`/Volumes/Kindle`, ~6.1 GB). Read:
   - Firmware: `cat /Volumes/Kindle/system/version.txt`
   - Serial prefix (device code) from `Settings → Device Info`; confirm `0PP`/PW4.
3. *(Optional)* back up the USB drive: `rsync -a /Volumes/Kindle/ ~/kindle-backup/`. The jailbreak itself doesn't wipe
   it; skip if the user doesn't care.

## Phase 1 — Jailbreak with SpiderCat

SpiderCat (by sparklerfish) is a **book-file exploit** — opening a crafted `.azw3` runs code as root.

1. Get the current `spidercat.azw3` from the **kindlemodding.org** jailbreak wizard (it picks the right exploit from your
   firmware + device code). Don't hardcode an old copy; use their current release. The book's embedded script fetches
   `jb.so` from kindlemodding.org — that network fetch is expected and is why Wi-Fi is needed here.
2. Copy it to the Kindle: `cp spidercat.azw3 /Volumes/Kindle/documents/`, then eject.
3. On the Kindle: **turn Wi-Fi ON**, open the **SpiderCat** book from the library, and follow its on-screen prompts.
4. Success looks like a `JAILBROKEN.txt` appearing in `documents/` (e.g. "You are jailbroken! (jb.sh …) SpiderCat
   Jailbreak"). Turn **Wi-Fi back OFF** once done.

## Phase 2 — Block OTA updates + package manager

The jailbreak installs a permanent update blocker, but confirm it and install the manager:

1. In the stock search bar, type `;kpm update` then `;kpm install jobman` (KPM = the current package manager; **KUAL is
   obsolete** on this stack).
2. Open **Jobman** → **Update Blocking**; it should read **"OTA updates are currently disabled."**
3. **Never tap "Enable OTA Updates."** With blocking active, Airplane Mode is no longer required.
4. *(Optional storage-fill as belt-and-suspenders: keep the drive near-full so an update image can't be staged — the
   jailbreak's hdnext blocker already handles this, so usually unnecessary.)*

## Phase 3 — Install Inkwell

**Inkwell** replaces Amazon's UI with an Alpine Linux userspace (boots Amazon's own bootloader+kernel — no custom kernel,
so no brick risk). It lives at **`github.com/pragyaangaur/inkwell`**, and its README says which release to use for a
Paperwhite 4.

1. Download that release's zip from the repo's Releases and **verify its SHA-256** against the release's
   `SHA256SUMS`. (Treat the download as untrusted: keep it in its own folder.)
2. Unzip. It holds two folders: `linux/` (`alpine.img` ~1 GB, `boot.sh`, `ownlinux.conf` and so on) and `documents/`
   (the `Inkwell` install, start, off and uninstall scriptlets). Copy both to the top of the Kindle's drive
   (`/Volumes/Kindle/`), merging `documents/` with the one already there. Eject.
3. Open the Kindle's library and tap the Inkwell install entry. Reboot → it boots to the **Inkwell home screen**.
   Recovery is always hold-Power ~40 s; "boot stock once" is in Inkwell's settings. Where the repo's own README
   differs from these steps, follow the README.
4. Inkwell has a built-in **Terminal** app on the device — a human-operated root shell, useful for sanity checks before
   SSH is up. Its banner shows the host IP it expects (`ssh you@192.168.15.201 …`).

## Phase 4 — Root SSH from the Mac (the hard-won recipe)

Inkwell runs **dropbear** key-only SSH: on **192.168.15.244** ports **22** and **2222** (USB, bound to `usb0`) and
**2022** (Wi-Fi, bound to all). The Mac's gadget iface is **en36** / service **"RNDIS/Ethernet Gadget 2"**, which DHCPs
to `192.168.15.201`.

### 4a. Keys
From the top of the rekindle checkout (`keys/` is ignored by git; the private key never leaves your machine):
```bash
mkdir -p keys && ssh-keygen -t ed25519 -f keys/kindle_ed25519 -N ''   # if not already made
# install the PUBLIC key on the Kindle's USB drive before/so Inkwell picks it up:
cp keys/kindle_ed25519.pub /Volumes/Kindle/linux/authorized_keys
```
Inkwell's `own-init` copies `linux/authorized_keys` into `/root/.ssh/authorized_keys` on boot.

### 4b. Connect (direct cable, as ROOT)
Because of gotcha #1, every connection must run as root:
```bash
sudo ssh -i keys/kindle_ed25519 -o IdentitiesOnly=yes \
  -o StrictHostKeyChecking=accept-new -p 2222 root@192.168.15.244 'id; uname -a'
```
Expect `uid=0(root)` and `Linux … armv7l`. If you get `No route to host`, you forgot `sudo` (gotcha #1). If it hangs
mid-work, the device napped (#5) — wake the screen and retry.

### 4c. Make it hands-off (optional)
Entering your Mac password for every `sudo ssh` is the only friction. Two options:
- **Scoped/temporary:** just re-enter the password; macOS caches sudo ~5 min.
- **Full autonomy (what the scripts in this repo assume, with `sudo -n`):** passwordless sudo —
  ```bash
  printf '%s ALL=(ALL) NOPASSWD: ALL\n' "$(id -un)" | sudo tee /etc/sudoers.d/rekindle-nopasswd >/dev/null \
    && sudo chmod 440 /etc/sudoers.d/rekindle-nopasswd && sudo visudo -cf /etc/sudoers.d/rekindle-nopasswd
  ```
  **Security tradeoff:** this grants any process running as your user passwordless root. Personal machine only.
  **Revoke:** `sudo rm /etc/sudoers.d/rekindle-nopasswd`.

### 4d. Wrapper scripts
This skill ships `scripts/kindle` and `scripts/kindle-cp` (the same as `bin/kindle` and `bin/kindle-cp`; set
`KINDLE_KEY` if your key is not `keys/kindle_ed25519` in the checkout):
```bash
kindle 'df -h /mnt/us'                 # run a root command on the Kindle
echo 'uname -a; free -m' | kindle sh   # pipe a script
kindle-cp mybook.epub                  # copy a file → /mnt/us/documents/ (default)
kindle-cp app.py /root/               # …or anywhere
```

### 4e. If internet breaks (gotcha #2 — undo it)
```bash
sudo networksetup -setdhcp "RNDIS/Ethernet Gadget 2"   # kill the bogus Kindle default route
networksetup -setairportnetwork en0 "<YourWiFi>"       # rejoin Wi-Fi if it dropped
netstat -rn -f inet | grep default                     # should show only your real gateway on en0
curl -sI https://apple.com | head -1                   # HTTP/2 200 == fixed
```
Verify the Kindle still answers afterward: `ipconfig getifaddr en36` should still be `192.168.15.x`.

## Phase 5 — Now you have a Linux box on E-ink

- **Env:** Alpine 3.24.2, armv7l, kernel 4.1.15-lab126. `/` is a ~976 MB loop (`alpine.img`); **`/mnt/us`** is the 6.1 GB
  Kindle store (books go in **`/mnt/us/documents`**, read by KOReader & Inkwell Books).
- **On-device tools:** `python3`, `python`, `rsync`, `scp`, dropbear. `/dev/fb0` is the **framebuffer** (write to it +
  the E-ink waveform ioctl to draw; there's no `fbink` preinstalled).
- **Sideload books:** `kindle-cp book.epub` or
  `rsync -e 'sudo -n ssh -i <key> -p 2222' *.epub root@192.168.15.244:/mnt/us/documents/`.
- **KOReader:** `;kpm install koreader` (stock UI) if desired.

## Quick reference

| Thing | Value |
|---|---|
| Kindle USB IP | `192.168.15.244` |
| SSH (USB) | dropbear ports **22**, **2222**, user **root**, key-only |
| SSH (Wi-Fi) | port **2022**, `0.0.0.0` |
| Mac gadget iface | **en36**, service "RNDIS/Ethernet Gadget 2", DHCP → `192.168.15.201` |
| Books dir | `/mnt/us/documents` |
| Framebuffer | `/dev/fb0`, 1072×1448 |
| Force reboot | hold **Power ~40 s** |
| Golden rule | **direct cable · root SSH · en36 stays on DHCP** |

> This runbook was distilled from a real end-to-end session: a PW4 on firmware 5.18.1.1.1 with Inkwell v1.2.3-pw4,
> an early PW4 repackaging from `github.com/MrGenom/Inkwell-pw4`. The steps match that stack, and Phase 3 has not
> been re-run with a current Inkwell release. Versions and download hashes drift — always pull current files from
> kindlemodding.org and the pragyaangaur/inkwell repo and verify them, rather than trusting any hash pinned here.
