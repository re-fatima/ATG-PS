#!/usr/bin/env python3
"""atg_run.py — headless Frida driver that runs ON THE PHONE (Termux, python3 + frida).

Spawns the game, loads atg_redirect.js, keeps it attached, and streams script
messages to stdout so they can be captured to a log file. Exits when a stop
file appears or after MAX_S seconds.

Usage (on phone):
  nohup python3 atg_run.py > ~/fr.log 2>&1 < /dev/null &
"""

import os
import sys
import time

import frida

DEVICE = "127.0.0.1:27042"
PKG = "com.doodlemobile.vicecity"
SCRIPT = "/data/data/com.termux/files/home/atg_redirect.js"
STOP = "/data/data/com.termux/files/home/atg_stop"
MAX_S = 1800
TICK_S = 15


def show(message, data):
    t = message.get("type")
    if t == "log":
        print("JS " + str(message.get("payload")), flush=True)
    elif t == "error":
        print("JSERR " + str(message.get("description")), flush=True)
        st = message.get("stack")
        if st:
            print(st, flush=True)
    else:
        print("MSG " + repr(message), flush=True)


def main():
    src = open(SCRIPT).read()
    dev = frida.get_device_manager().add_remote_device(DEVICE)
    pid = dev.spawn([PKG])
    print("spawned pid=%d" % pid, flush=True)
    session = dev.attach(pid)
    session.on("detached", lambda reason, *a: print("DETACHED %s" % reason, flush=True))
    script = session.create_script(src)
    script.on("message", show)
    script.load()
    dev.resume(pid)
    print("resumed", flush=True)
    t0 = time.time()
    while time.time() - t0 < MAX_S:
        if os.path.exists(STOP):
            print("stop file seen", flush=True)
            break
        time.sleep(TICK_S)
        print("tick %ds" % int(time.time() - t0), flush=True)
    try:
        dev.kill(pid)
    except Exception:
        pass


if __name__ == "__main__":
    main()
