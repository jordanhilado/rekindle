#!/usr/bin/env python3
"""powerwatch: sleep and wake for KOReader running under Inkwell.

On a stock Kindle, Amazon's powerd watches the power button, tells KOReader
"goingToScreenSaver", suspends the Kindle, and says "outOfScreenSaver" when it
wakes. Under Inkwell every app handles sleep itself (src/ui/sleep.h), and
KOReader is not an Inkwell app, so while it runs nothing would.

This runs beside KOReader and plays powerd's part, sleeping the way Inkwell's
sleep_now() does:
  - the power button, KOReader's Sleep menu entry, or 15 minutes without a
    touch starts it
  - KOReader is told first, so it saves its place and draws its sleep screen
  - the frontlight goes off, and the Kindle suspends (echo mem)
  - with Inkwell's "keep SSH over Wi-Fi on while asleep" flags set, or when
    the kernel refuses to suspend (USB cable in), it only looks asleep and
    waits for the power button
  - on wake the light comes back and KOReader redraws

Usage: powerwatch.py <run-dir>, where <run-dir> holds two FIFOs:
  events    lines for KOReader, read through the lipc-wait-event stand-in
  requests  words from liblipclua.lua: "sleep", "activity"
"""
import glob
import os
import select
import signal
import struct
import sys
import time

# Inkwell's IDLE_SECS. The variable is for testing the idle path quickly.
IDLE_SECS = int(os.environ.get("KOREADER_INKWELL_IDLE_SECS", 15 * 60))
LIGHT = "/sys/class/backlight/bl/brightness"
SSH_WIFI_FLAG = "/mnt/us/linux/ssh-wifi"
SSH_AWAKE_FLAG = "/mnt/us/linux/ssh-wifi.awake"
# How long KOReader gets to save its place and put its sleep screen on the
# panel before the light goes off and the Kindle suspends.
SETTLE_SECS = 3.0

INPUT_EVENT = struct.Struct("@llHHi")
EV_KEY, KEY_POWER = 1, 116


def read_int(path):
    try:
        with open(path) as f:
            return int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return -1


def write_text(path, text):
    try:
        with open(path, "w") as f:
            f.write(text)
        return True
    except OSError:
        return False


def open_inputs():
    """The power buttons (the PW4 has two that report the same press) and
    every other input device, which only counts as activity."""
    power, other = [], []
    for sysdir in sorted(glob.glob("/sys/class/input/event*")):
        try:
            with open(sysdir + "/device/name") as f:
                name = f.read().strip()
            fd = os.open("/dev/input/" + os.path.basename(sysdir), os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        (power if ("power" in name or "onkey" in name) else other).append(fd)
    return power, other


def power_pressed(fd):
    """Drains fd; True if it held a power-button press."""
    pressed = False
    while True:
        try:
            data = os.read(fd, INPUT_EVENT.size * 32)
        except (BlockingIOError, OSError):
            break
        if not data:
            break
        for off in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size):
            _, _, etype, code, value = INPUT_EVENT.unpack_from(data, off)
            if etype == EV_KEY and code == KEY_POWER and value == 1:
                pressed = True
    return pressed


def drain(fds, secs=0.0):
    end = time.monotonic() + secs
    while True:
        for fd in fds:
            try:
                while os.read(fd, 4096):
                    pass
            except (BlockingIOError, OSError):
                pass
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.05, left))


class Watcher:
    def __init__(self, run_dir):
        # Both FIFOs are opened read-write and kept open: KOReader's side
        # then never sees end-of-file, and writers never block.
        self.events = os.open(run_dir + "/events", os.O_RDWR)
        self.requests = os.open(run_dir + "/requests", os.O_RDWR | os.O_NONBLOCK)
        self.power, self.other = open_inputs()
        self.saved_light = -1

    def tell_koreader(self, line):
        os.write(self.events, (line + "\n").encode())

    def wait_for_power(self):
        drain(self.power)
        while True:
            ready, _, _ = select.select(self.power, [], [])
            if any([power_pressed(fd) for fd in ready]):
                return

    def sleep_now(self):
        self.tell_koreader("goingToScreenSaver 2")
        time.sleep(SETTLE_SECS)
        self.tell_koreader("readyToSuspend 0")
        time.sleep(0.2)
        started = time.time()
        self.saved_light = read_int(LIGHT)
        write_text(LIGHT, "0\n")
        os.sync()
        if not self.power:
            # No button to wake with: never suspend, never lock the user out.
            time.sleep(1)
        elif os.path.exists(SSH_WIFI_FLAG) and os.path.exists(SSH_AWAKE_FLAG):
            self.wait_for_power()
        elif not write_text("/sys/power/state", "mem\n"):
            # Refused (a busy driver, or the USB cable in): stay on the sleep
            # screen until the button instead of waking straight back up.
            self.wait_for_power()
        self.restore_light()
        # The press that woke the Kindle can still be on its way.
        drain(self.power + self.other + [self.requests], 0.6)
        self.tell_koreader("wakeupFromSuspend %d" % max(0, int(time.time() - started)))
        self.tell_koreader("outOfScreenSaver 1")

    def restore_light(self):
        if self.saved_light >= 0:
            write_text(LIGHT, "%d\n" % self.saved_light)
            self.saved_light = -1

    def run(self):
        last_input = time.monotonic()
        while True:
            wait = max(1.0, IDLE_SECS - (time.monotonic() - last_input))
            ready, _, _ = select.select(self.power + self.other + [self.requests], [], [], wait)
            want_sleep = False
            for fd in ready:
                if fd in self.power:
                    want_sleep = power_pressed(fd) or want_sleep
                elif fd == self.requests:
                    try:
                        words = os.read(fd, 4096).decode(errors="replace").split()
                    except (BlockingIOError, OSError):
                        words = []
                    want_sleep = "sleep" in words or want_sleep
                else:
                    drain([fd])
            if ready:
                last_input = time.monotonic()
            elif time.monotonic() - last_input >= IDLE_SECS:
                want_sleep = True
            if want_sleep:
                self.sleep_now()
                last_input = time.monotonic()


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: powerwatch.py <run-dir>")
    # Die with the launcher, however it ends: a watcher left behind would go on
    # putting the Kindle to sleep underneath Inkwell's own apps.
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, int(signal.SIGTERM))  # PR_SET_PDEATHSIG
    except (ImportError, OSError, AttributeError):
        pass
    if os.getppid() == 1:
        sys.exit(0)
    watcher = Watcher(sys.argv[1])

    def stop(*_):
        watcher.restore_light()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGHUP, stop)
    watcher.run()


if __name__ == "__main__":
    main()
