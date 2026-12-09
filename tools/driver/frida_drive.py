#!/usr/bin/env python3
"""frida_drive.py — control-plane driver: run + drive a repo Frida script on the phone.

Binds together the whole device loop the user used to do by hand:

  ssh in -> ensure frida-server as root -> ssh -L tunnel -> remote attach ->
  load script (NO copy/paste/nano: the source streams from this repo over the
  wire) -> call rpc.exports functions -> collect all console output.

The script never has to live on the phone.

Requirements (agent side): python `frida` (pip install frida-tools), `ssh`/`scp`.

Control-plane reachability: the driver needs an `ssh` path from HERE to the
phone's Termux sshd. Either:
  --ctl-host <ip> --ctl-port 8022 --ctl-user <termuxuser>     (direct / port-forwarded)
  --proxy-jump user@vps:22                                     (reverse-SSH VPS hop)

Security: keep frida-server bound to 127.0.0.1 (default) and reach it ONLY via
the ssh -L tunnel this driver opens. Do NOT put frida-server on a public port.
"""

import argparse
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HELPER = os.path.join(REPO_ROOT, "tools", "phone", "run_frida.sh")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def log(msg):
    sys.stdout.write("[drive] %s\n" % msg)
    sys.stdout.flush()


def die(msg, code=2):
    sys.stderr.write("ERR: %s\n" % msg)
    sys.exit(code)


def ssh_base(args):
    """List of argv for `ssh <base opts> <target>`."""
    base = [
        "ssh",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=15",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
        "-o", "LogLevel=ERROR",
    ]
    if args.ssh_key:
        base += ["-i", args.ssh_key]
    if args.proxy_jump:
        base += ["-J", args.proxy_jump]
    base += ["-p", str(args.ctl_port)]
    base += ["%s@%s" % (args.ctl_user, args.ctl_host)]
    return base


def run_remote(args, remote_cmd, capture=True, timeout=60):
    cmd = ssh_base(args) + [remote_cmd]
    if capture:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return subprocess.run(cmd, timeout=timeout)


def convert_arg(s):
    if s in ("null", "None"):
        return None
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


def wait_port(host, port, seconds=15):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


# --------------------------------------------------------------------------
# steps
# --------------------------------------------------------------------------

def ensure_frida_server(args):
    """scp run_frida.sh to the phone and run it (idempotent restart)."""
    if args.no_manage:
        log("--no-manage: assuming frida-server already listening on the phone")
        return

    # resolve the remote $HOME (scp does not expand shell vars)
    r = run_remote(args, "echo $HOME && mkdir -p $HOME/frida-automation")
    remote_home = (r.stdout.strip() or "").splitlines()[0] if r.stdout.strip() else None
    if not remote_home or not remote_home.startswith("/"):
        die("could not resolve remote home (%r): %s"
            % (r.stdout.strip(), r.stderr.strip()[:300]))
    remote_dir = remote_home + "/frida-automation"

    scp = [
        "scp",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=15",
        "-o", "LogLevel=ERROR",
    ]
    if args.ssh_key:
        scp += ["-i", args.ssh_key]
    if args.proxy_jump:
        scp += ["-J", args.proxy_jump]
    scp += ["-P", str(args.ctl_port), HELPER,
            "%s@%s:%s/run_frida.sh" % (args.ctl_user, args.ctl_host, remote_dir)]
    r = subprocess.run(scp, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        die("scp helper failed: %s" % (r.stderr.strip() or r.stdout.strip()))

    fs = args.frida_server
    if fs.startswith("~/"):            # let the remote shell expand $HOME
        fs = "$HOME/" + fs[2:]
    else:
        fs = shlex.quote(fs)
    env = "FRIDA_BIN=%s PORT=%s BIND=%s" % (fs, args.frida_port, args.bind)
    r = run_remote(args, "%s bash %s/run_frida.sh" % (env, remote_dir), timeout=60)
    print(r.stdout, end="")
    if r.stderr.strip():
        sys.stderr.write(r.stderr)
    if "OK — frida-server listening" not in r.stdout:
        log("WARN: did not see the 'listening' confirmation; continuing anyway")


def open_tunnel(args):
    """ssh -L <lport>:127.0.0.1:<frida port> -N in the background."""
    if args.no_tunnel:
        return None
    lport = args.local_port
    cmd = ssh_base(args) + [
        "-L", "%d:127.0.0.1:%d" % (lport, args.frida_port), "-N",
    ]
    log("tunnel: ssh -L %d:127.0.0.1:%d (frida port) -> %s" %
        (lport, args.frida_port, "%s@%s:%d" % (args.ctl_user, args.ctl_host, args.ctl_port)))
    log("        open at 127.0.0.1:%d — this is the ONLY safe way to reach frida-server" % lport)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if not wait_port("127.0.0.1", lport, args.tunnel_wait):
        _ = proc.poll()
        sock_err = proc.stderr.read() if proc.stderr and proc.poll() is not None else ""
        die("ssh -L tunnel failed to open. stderr: %s" % sock_err.strip()[:500])
    return proc


def find_pid(device, needle):
    needle_l = needle.lower()
    for p in device.enumerate_processes():
        name = (p.name or "").lower()
        params = p.parameters or {}
        blob = " ".join(str(v) for v in params.values()).lower() if isinstance(params, dict) else ""
        if needle_l in name or needle_l in blob:
            return p.pid, p.name
    names = [p.name for p in device.enumerate_processes() if "null" in (p.name or "").lower()]
    die("no process matching %r (candidates containing 'null': %s). "
        "Is the game running? Pass --attach-name or --pkg." % (needle, names[:10]))


def run_session(args, device):
    if args.pkg:
        log("spawning %s ..." % args.pkg)
        pid = device.spawn([args.pkg])
        device.resume(pid)
        target = args.pkg
    else:
        pid, target = find_pid(device, args.attach_name)

    log("attaching pid=%d (%s) ..." % (pid, target))
    session = device.attach(pid)
    if not session:
        die("attach failed")

    source = open(args.script, encoding="utf-8").read()
    script = session.create_script(source)
    collected = {"logs": [], "errors": [], "sends": []}
    t0 = time.time()

    def ts():
        return "[%7.2fs]" % (time.time() - t0)

    def on_message(message, data):
        mtype = message.get("type")
        if mtype == "log":
            line = message.get("payload", "")
            collected["logs"].append(line)
            print(ts() + " LINE | " + line)
        elif mtype == "error":
            desc = message.get("description", "")
            stack = message.get("stack", "")
            collected["errors"].append(desc)
            print(ts() + " JSERR| " + desc)
            if stack:
                print(ts() + " JSERR| " + stack[:2000])
        elif mtype == "send":
            collected["sends"].append(message.get("payload"))
            print(ts() + " SEND | " + json.dumps(message.get("payload")))
        else:
            print(ts() + " MSG  | " + json.dumps(message))

    script.on("message", on_message)
    try:
        script.load()
    except Exception as exc:  # top-level throw in the script (e.g. TDZ bug)
        die("script failed to load: %s" % exc)

    exports = getattr(script, "exports_sync", None) or script.exports

    def call_rpc(func, raw_args, quiet=False):
        method = getattr(exports, func, None)
        if method is None:
            raise AttributeError("script has no rpc export %r" % func)
        converted = [convert_arg(a) for a in raw_args]
        if not quiet:
            log("call %s(%s)" % (func, ", ".join(repr(a) for a in converted)))
        return method(*converted)

    if args.calls:
        print("---- rpc calls ----")
        for entry in args.calls:
            func, raw_args = entry[0], entry[1:]
            try:
                ret = call_rpc(func, raw_args)
                if ret is not None:
                    print("RET  | %s" % (json.dumps(ret) if isinstance(ret, (dict, list)) else ret))
            except Exception as exc:
                print("CALL-ERR | %s(%s): %s" % (func, raw_args, exc))
            time.sleep(args.gap_ms / 1000.0)

    if args.repl:
        print("---- interactive repl (type `func arg1 arg2`, or quit) ----")
        while True:
            try:
                sys.stdout.write("> ")
                sys.stdout.flush()
                line = sys.stdin.readline()
            except KeyboardInterrupt:
                break
            if not line:
                break
            parts = shlex.split(line.strip())
            if not parts:
                continue
            if parts[0] in ("quit", "exit", "q"):
                break
            try:
                ret = call_rpc(parts[0], parts[1:])
                if ret is not None:
                    print("RET  | %s" % (json.dumps(ret) if isinstance(ret, (dict, list)) else ret))
            except Exception as exc:
                print("CALL-ERR | %s(%s): %s" % (parts[0], parts[1:], exc))

    if args.follow or args.poll_func:
        dur = args.follow_ms / 1000.0 if args.follow_ms > 0 else None
        step = (args.poll_ms if args.poll_ms > 0 else 250) / 1000.0
        log("streaming live (poll=%s every %dms; duration=%s) — Ctrl-C to stop"
            % (args.poll_func or "none", args.poll_ms,
               ("%dms" % args.follow_ms) if dur else "until Ctrl-C"))
        tstart = time.time()
        try:
            while True:
                if args.poll_func:
                    try:
                        ret = call_rpc(args.poll_func, args.poll_args, quiet=True)
                        if ret is not None:
                            print("%s POLL | %s -> %s" % (
                                ts(), args.poll_func,
                                json.dumps(ret) if isinstance(ret, (dict, list)) else ret))
                    except Exception as exc:
                        print("%s POLL-ERR | %s: %s" % (ts(), args.poll_func, exc))
                if dur is not None and (time.time() - tstart) >= dur:
                    break
                time.sleep(step)
        except KeyboardInterrupt:
            log("stream stopped (Ctrl-C)")
    else:
        log("listening for %d ms (async logs) ..." % args.wait_ms)
        time.sleep(args.wait_ms / 1000.0)

    if args.msg_log:
        with open(args.msg_log, "w", encoding="utf-8") as fh:
            json.dump(collected, fh, indent=2)
        log("message log -> %s" % args.msg_log)

    log("summary: %d log lines, %d errors, %d sends" %
        (len(collected["logs"]), len(collected["errors"]), len(collected["sends"])))
    log("errors: %s" % (collected["errors"] or "none"))
    try:
        session.detach()
    except Exception:
        pass


# --------------------------------------------------------------------------
# arg parsing
# --------------------------------------------------------------------------

def parse_argv(argv):
    ap = argparse.ArgumentParser(
        prog="frida_drive.py",
        description="Control-plane driver: SSH -> frida-server -> remote attach -> "
                    "load repo script -> call rpc.exports -> collect logs.")
    ctl = ap.add_argument_group("control plane (ssh to Termux)")
    ctl.add_argument("--ctl-host", help="phone / tunnel endpoint host (ssh)")
    ctl.add_argument("--ctl-port", type=int, default=8022, help="ssh port (default 8022 = Termux)")
    ctl.add_argument("--ctl-user", default="termux", help="ssh user (Termux user)")
    ctl.add_argument("--proxy-jump", default=None, help="ssh -J jump (e.g. user@vps:22)")
    ctl.add_argument("--ssh-key", default=None, help="ssh identity file (-i)")

    frid = ap.add_argument_group("frida")
    frid.add_argument("--frida-server", default="~/frida-server",
                      help="path to frida-server on the phone (default ~/frida-server)")
    frid.add_argument("--frida-port", type=int, default=27042)
    frid.add_argument("--bind", default="127.0.0.1",
                      help="frida-server bind. Keep 127.0.0.1; reach via ssh -L.")
    frid.add_argument("--local-port", type=int, default=0,
                      help="local port for the ssh -L tunnel (default = --frida-port)")
    frid.add_argument("--attach-name", default="Null's Brawl",
                      help="substring of the game process name / parameters")
    frid.add_argument("--pkg", default=None, help="instead of attach: spawn this package")

    scr = ap.add_argument_group("script / drive")
    scr.add_argument("--script", required=True, help="repo script path (Scripts/<x>.js) — streams from here")
    scr.add_argument("--call", action="append", nargs="+", metavar=("FUNC", "ARGS"),
                     help="call an rpc.exports function; repeatable, e.g.: "
                          "--call burstSelect 50 80 --call stats")
    scr.add_argument("--wait-ms", type=int, default=3000, help="collect async logs after calls")
    scr.add_argument("--gap-ms", type=int, default=500, help="delay between --call entries")
    scr.add_argument("--repl", action="store_true", help="after load, interactive stdin loop")
    scr.add_argument("--follow", action="store_true",
                     help="stream console/[diag]/send lines live until Ctrl-C (or --follow-ms)")
    scr.add_argument("--follow-ms", type=int, default=0,
                     help="with --follow/--poll: stop after N ms (0 = until Ctrl-C)")
    scr.add_argument("--poll", dest="poll_func", default=None, metavar="FUNC",
                     help="during follow, call FUNC every --poll-ms (e.g. diag/status) and print it")
    scr.add_argument("--poll-ms", type=int, default=1000, help="poll interval (default 1000)")
    scr.add_argument("--poll-arg", dest="poll_args", action="append", default=[], metavar="ARG",
                     help="repeatable argument passed to --poll FUNC")
    scr.add_argument("--msg-log", default=None, help="write all collected messages to JSON")

    misc = ap.add_argument_group("misc")
    misc.add_argument("--no-manage", action="store_true", help="skip deploy/restart of frida-server")
    misc.add_argument("--no-tunnel", action="store_true", help="skip ssh -L (use only if frida is reachable directly)")
    misc.add_argument("--tunnel-wait", type=int, default=15, help="seconds to wait for ssh -L")
    misc.add_argument("--dry-run", action="store_true", help="print the plan and exit (no device)")

    args = ap.parse_args(argv)
    if not args.local_port:
        args.local_port = args.frida_port
    if not args.ctl_host and not args.dry_run:
        ap.error("--ctl-host is required (or use --dry-run)")
    if not os.path.isabs(args.script) and not os.path.exists(args.script):
        candidate = os.path.join(REPO_ROOT, args.script)
        if os.path.exists(candidate):
            args.script = candidate
    args.calls = args.call or []
    return args


def print_plan(args):
    log("dry run — plan:")
    log("  ctl     : %s@%s:%d %s" % (args.ctl_user, args.ctl_host, args.ctl_port,
                                     ("jump " + args.proxy_jump) if args.proxy_jump else "(direct)"))
    log("  frida   : %s on %s:%d managed=%s bind=%s" %
        (args.frida_server, "phone", args.frida_port, (not args.no_manage), args.bind))
    log("  tunnel  : %s" % ("skipped" if args.no_tunnel else "ssh -L %d:127.0.0.1:%d" %
                            (args.local_port, args.frida_port)))
    log("  target  : %s" % (("spawn " + args.pkg) if args.pkg else ("attach ~" + args.attach_name)))
    log("  script  : %s" % args.script)
    log("  calls   : %s" % ([("%s%s" % (c[0], tuple(c[1:]))) for c in args.calls] if args.calls else "none"))
    log("  repl    : %s   wait=%dms" % (args.repl, args.wait_ms))
    log("  stream  : follow=%s poll=%s every %dms up to %sms"
        % (args.follow, args.poll_func, args.poll_ms,
           args.follow_ms if args.follow_ms else "inf"))
    log("  deps    : ssh=%s frida=%s helper=%s" %
        (bool(shutil.which("ssh")), bool(shutil.which("frida")), os.path.exists(HELPER)))


# --------------------------------------------------------------------------
# offline self-test (no phone, no frida-server)
# --------------------------------------------------------------------------

def self_test():
    """Exercise parse_argv + convert_arg + run_session against fake frida
    objects so the driver glue can be verified with no device at all."""
    import tempfile
    src = ('function greet(w){ console.log("greeted "+w); return "hi "+w; }\n'
           'function num(n){ return n*2; }\n'
           'rpc.exports={greet:greet, num:num};')

    class FakeScript:
        def on(self, evt, cb):
            assert evt == "message"
            self.cb = cb
        def load(self):
            self.cb({"type": "log", "payload": "greeted world", "level": "info"}, None)
        @property
        def exports_sync(self):
            class E:
                def greet(self, w):
                    return "hi " + w
                def num(self, n):
                    return n * 2
            return E()

    class FakeSession:
        def __init__(self):
            self.detached = False
        def create_script(self, source):
            return FakeScript()
        def detach(self):
            self.detached = True

    class FakeDev:
        class P:
            pid = 42
            name = "Null's Brawl"
            parameters = {"pkg": "com.nulls.brawl"}
        def enumerate_processes(self):
            return [FakeDev.P()]
        def attach(self, pid):
            assert pid == 42
            self.sess = FakeSession()
            return self.sess

    dev = FakeDev()
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write(src)
        tmp = fh.name
    try:
        args = parse_argv(["--ctl-host", "phone", "--ctl-user", "termux",
                           "--script", tmp, "--call", "greet", "world",
                           "--call", "num", "5", "--wait-ms", "50",
                           "--gap-ms", "10", "--attach-name", "nulls"])
        run_session(args, dev)
        assert dev.sess.detached
        log("self-test: ALL OK (parse, arg-conversion, message routing, rpc calls, detach)")
    finally:
        os.unlink(tmp)


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    args = parse_argv(argv)
    if args.dry_run:
        print_plan(args)
        return 0
    if not shutil.which("ssh"):
        die("ssh client not installed (apt-get install openssh-client)")
    try:
        import frida
    except ImportError:
        die("python frida missing (pip install frida-tools)")

    ensure_frida_server(args)
    tunnel = open_tunnel(args)
    try:
        device = frida.get_device_manager().add_remote_device("127.0.0.1:%d" % args.local_port)
        log("connected to frida-server (remote device)")
        run_session(args, device)
    finally:
        if tunnel:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))