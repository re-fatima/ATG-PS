/*
 * atg_redirect.js — Auto Theft Gangsters v1.19 (com.doodlemobile.vicecity)
 * server redirect + runtime-debug hook.
 *
 * The client hardcodes `gangsterlogin.galaxyaura.com:9777` (+ classic
 * `gangsterlogin2.galaxyaura.com:9777`) as its login gate. Those domains are
 * NXDOMAIN today, so this script makes the raw-socket connects land on the
 * revival server:
 *
 *   1. `getaddrinfo` is overridden for the galaxyaura hosts so
 *      `Dns.GetHostEntry` does not blow up: it returns our target IP.
 *   2. `connect` rewrites any IPv4 connect whose destination port is 9777 or
 *      9555 to the target ip:port, while leaving every other connection
 *      untouched.
 *
 * Default target is the public endpoint of the revival server running in THIS
 * sandbox (`tools/publish_server.sh` opens a pinggy TCP tunnel
 * `<sandbox>:13103` -> `tcp://<host>:<port>`), so the client connects to the
 * real server over the internet and the server console/logs stay here.
 * Override per-session with the setTarget rpc.
 *
 * rpc.exports (call from frida_drive.py):
 *   redirect(true/false)  enable/disable redirecting
 *   setTarget(ip, port)   change the target server
 *   diag()                {enabled, targetIp, targetPort, hits, last}
 *   stats()               same counter info
 *
 * Frida gotchas respected: no top-level `send`/`recv` consts (reserved).
 */
'use strict';

// public pinggy TCP endpoint that forwards to 13103 in this sandbox.
// Re-run tools/publish_server.sh if the tunnel is re-created (endpoint changes).
var TARGET_IP = '127.0.0.1';   // phone localhost -> ssh -R -> sandbox server
var TARGET_PORT = 13103;
var LOGIN_PORT = 9777;     // hardcoded gate port in the client
var LEGACY_GAME_PORT = 9555; // fallback game hop the old client would use
var EXTRA_GAME_PORTS = [15589, 21059]; // ports the repack/dev client uses (Railway proxy)
var ENABLED = true;
var VERBOSE = false;   // log every DNS lookup + AF_INET connect (diagnostics)

// old server host names / addresses the client may still try
var OLD_HOSTS = [
    'gangsterlogin.galaxyaura.com',
    'gangsterlogin2.galaxyaura.com',
    'ec2-52-91-30-19.compute-1.amazonaws.com',
    'proxy.rlwy.net',      // repack client's game/login hop (Railway TCP proxy)
];

// addresses that are the public front of OUR server — any connect to these is
// also rerouted into the tunnel (catches the post-login game hop the gate
// advertises, which would otherwise bypass the tunnel).
var SELF_HOSTS = ['78.154.103.21', '127.0.0.1', '66.33.22.242'];

var HITS = 0;
var LAST = null;

function log() {
    var args = Array.prototype.slice.call(arguments);
    console.log('[atg] ' + args.join(' '));
}

// s_addr / h_addr are stored in NETWORK byte order (big-endian). Frida's
// readU32/writeU32 are little-endian on ARM, so these helpers serialize the
// dotted quad directly to/from the 4 network-order bytes.
function ipToU32(ip) {
    var p = ip.split('.').map(function (x) { return parseInt(x, 10) & 0xff; });
    return ((p[3] << 24) | (p[2] << 16) | (p[1] << 8) | p[0]) >>> 0;
}

function u32ToIp(v) {
    v = v >>> 0;
    return [v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff].join('.');
}

// ---------------------------------------------------------------------------
// getaddrinfo override (so .NET's Dns.GetHostEntry("gangsterlogin...") works)
// ---------------------------------------------------------------------------
// arm64 addrinfo: int ai_flags, ai_family, ai_socktype, ai_protocol,
//   socklen_t ai_addrlen (16), pad, struct sockaddr* ai_addr (24),
//   char* ai_canonname (32), struct addrinfo* ai_next (40); total 48
// arm    addrinfo: int ai_flags, ai_family, ai_socktype, ai_protocol,
//   socklen_t ai_addrlen (16), struct sockaddr* ai_addr (20),
//   char* ai_canonname (24), struct addrinfo* ai_next (28); total 32

var AF_INET = 2, AF_INET6 = 10;
var KEEP = [];   // pin allocations handed back to the client (avoid GC)

function be16(x) { return ((x & 0xff) << 8) | ((x >> 8) & 0xff); }

// write ::ffff:a.b.c.d into a 16-byte in6_addr at ptr
function writeV4Mapped(ptr, ip) {
    for (var i = 0; i < 10; i++) ptr.add(i).writeU8(0);
    ptr.add(10).writeU8(0xff);
    ptr.add(11).writeU8(0xff);
    var p = ip.split('.').map(function (x) { return parseInt(x, 10) & 0xff; });
    ptr.add(12).writeU8(p[0]);
    ptr.add(13).writeU8(p[1]);
    ptr.add(14).writeU8(p[2]);
    ptr.add(15).writeU8(p[3]);
}

function make_addrinfo(with_ai, sockaddr, family, addrlen) {
    var is64 = Process.pointerSize === 8;
    var ai = Memory.alloc(is64 ? 48 : 32);
    var canon = Memory.allocUtf8String('');
    ai.writeInt(0);                 // ai_flags
    ai.add(4).writeInt(family);     // ai_family
    ai.add(8).writeInt(with_ai ? 1 : 0); // ai_socktype = SOCK_STREAM
    ai.add(12).writeInt(with_ai ? 6 : 0); // ai_protocol = IPPROTO_TCP
    ai.add(16).writeInt(addrlen);   // ai_addrlen
    ai.add(is64 ? 24 : 20).writePointer(sockaddr);
    ai.add(is64 ? 32 : 24).writePointer(canon);
    ai.add(is64 ? 40 : 28).writePointer(NULL);
    KEEP.push(canon, ai);
    return ai;
}

function make_sockaddr_in(ip, port) {
    var sa = Memory.alloc(16);
    sa.writeU16(AF_INET);
    sa.add(2).writeU16(be16(port));
    sa.add(4).writeU32(ipToU32(ip));
    KEEP.push(sa);
    return sa;
}

function make_sockaddr_in6(ip, port) {
    var sa = Memory.alloc(28);
    sa.writeU16(AF_INET6);
    sa.add(2).writeU16(be16(port));
    sa.add(4).writeU32(0);          // flowinfo
    writeV4Mapped(sa.add(8), ip);
    sa.add(24).writeU32(0);         // scope_id
    KEEP.push(sa);
    return sa;
}

var orig_getaddrinfo = null;
// Frida 17: `Module` is a constructor; resolve libc exports from the module.
function libc_export(name) {
    return Process.getModuleByName('libc.so').findExportByName(name);
}
function attach_gai(fnName) {
    try {
        var p = libc_export(fnName);
        if (p === null) { log('no ' + fnName + ' export'); return; }
        Interceptor.attach(p, {
            onEnter: function (args) {
                var n = args[0];
                this.node = (n && !n.isNull()) ? n.readCString() : null;
                this.res_ptr = args[3]; // struct addrinfo** res
                var hints = args[2];
                this.hint_family = (hints && !hints.isNull()) ? hints.add(4).readInt() : 0;
            },
            onLeave: function (retval) {
                if (VERBOSE && this.node !== null) log(fnName + '("' + this.node + ') fam=' + this.hint_family);
                if (!ENABLED || this.node === null || !this.res_ptr || this.res_ptr.isNull()) return;
                var needle = this.node.toLowerCase();
                var isOld = OLD_HOSTS.some(function (h) { return needle.indexOf(h) !== -1; });
                if (!isOld) return;
                var famV6 = (this.hint_family === AF_INET6 || this.hint_family === 0);
                var ai = famV6
                    ? make_addrinfo(true, make_sockaddr_in6(TARGET_IP, 0), AF_INET6, 28)
                    : make_addrinfo(true, make_sockaddr_in(TARGET_IP, 0), AF_INET, 16);
                this.res_ptr.writePointer(ai);
                retval.replace(0);
                log(fnName + '("' + this.node + '") -> ' + TARGET_IP + (famV6 ? ' (v6)' : ''));
            }
        });
        log(fnName + ' hook installed');
    } catch (e) {
        log(fnName + ' hook FAILED: ' + e);
    }
}

function install_getaddrinfo() {
    attach_gai('getaddrinfo');
    attach_gai('android_getaddrinfo');
}

// ---------------------------------------------------------------------------
// connect rewrite (authoritative: fixes dest ip AND port regardless of how the
// client resolved the host)
// ---------------------------------------------------------------------------
function install_connect() {
    var connect_ptr = libc_export('connect');
    if (connect_ptr === null) {
        log('no connect export — cannot redirect');
        return;
    }
    var errno_fn = null;
    try { errno_fn = new NativeFunction(libc_export('__errno'), 'pointer', []); } catch (e) {}
    try {
    Interceptor.attach(connect_ptr, {
        onEnter: function (args) {
            this.addr = args[1];
            this.doRewrite = false;
            if (this.addr.isNull()) return;
            var family = this.addr.readU16();
            var port, ip;
            if (family === AF_INET) {
                port = be16(this.addr.add(2).readU16());
                ip = u32ToIp(this.addr.add(4).readU32());
            } else if (family === AF_INET6) {
                port = be16(this.addr.add(2).readU16());
                var b = this.addr.add(8);
                if (b.add(10).readU8() === 0xff && b.add(11).readU8() === 0xff) {
                    ip = [b.add(12).readU8(), b.add(13).readU8(),
                          b.add(14).readU8(), b.add(15).readU8()].join('.');
                } else {
                    ip = 'v6'; // native IPv6 — still catchable by port
                }
            } else {
                return; // AF_UNIX etc.
            }
            if (VERBOSE) log('conn ' + ip + ':' + port + ' fam=' + family);
            if (!ENABLED) {   // capture-only (passthrough): record dev fds, no rewrite
                if (ip === '66.33.22.242' || EXTRA_GAME_PORTS.indexOf(port) !== -1) {
                    CAPTURE_FDS[args[0].toInt32()] = true;
                    log('CAP fd=' + args[0].toInt32() + ' ' + ip + ':' + port);
                }
                return;
            }
            var isSelf = SELF_HOSTS.indexOf(ip) !== -1 || ip === TARGET_IP;
            if (port === LOGIN_PORT || port === LEGACY_GAME_PORT ||
                EXTRA_GAME_PORTS.indexOf(port) !== -1 || isSelf) {
                this.addr.add(2).writeU16(be16(TARGET_PORT));
                if (family === AF_INET) {
                    this.addr.add(4).writeU32(ipToU32(TARGET_IP));
                } else {
                    writeV4Mapped(this.addr.add(8), TARGET_IP);
                    this.addr.add(24).writeU32(0);
                }
                this.doRewrite = true;
                CAPTURE_FDS[args[0].toInt32()] = true;
                HITS++;
                LAST = ip + ':' + port + ' -> ' + TARGET_IP + ':' + TARGET_PORT;
                log('connect ' + LAST);
            }
        },
        onLeave: function (retval) {
            if (!this.doRewrite) return;
            var r = retval.toInt32();
            if (r < 0) {
                var en = errno_fn ? errno_fn().readInt() : -1;
                log('connect to ' + TARGET_IP + ':' + TARGET_PORT + ' FAILED retval=' + r +
                    ' errno=' + en);
            }
        }
    });
    log('connect hook installed (rewrite :' + LOGIN_PORT + '/:' + LEGACY_GAME_PORT + ' -> ' +
        TARGET_IP + ':' + TARGET_PORT + ')');
    } catch (e) {
        log('connect hook FAILED: ' + e);
    }
}

// ---------------------------------------------------------------------------
// gethostbyname override — Unity 4.7 / old Mono's Dns.GetHostEntry uses the
// legacy resolver, not getaddrinfo. Without this the dead galaxyaura.com
// domains never resolve and the gate connect is never attempted.
// ---------------------------------------------------------------------------
function make_hostent(ip) {
    var is64 = Process.pointerSize === 8;
    var name = Memory.allocUtf8String('gangsterlogin.galaxyaura.com');
    var addr = Memory.alloc(4);
    addr.writeU32(ipToU32(ip));
    var aliases = Memory.alloc(is64 ? 8 : 4);
    aliases.writePointer(NULL);
    var addrlist = Memory.alloc(is64 ? 16 : 8);
    addrlist.writePointer(addr);
    addrlist.add(is64 ? 8 : 4).writePointer(NULL);
    var he = Memory.alloc(is64 ? 32 : 20);
    he.writePointer(name);                              // h_name
    he.add(is64 ? 8 : 4).writePointer(aliases);         // h_aliases
    he.add(is64 ? 16 : 8).writeInt(AF_INET);            // h_addrtype
    he.add(is64 ? 20 : 12).writeInt(4);                 // h_length
    he.add(is64 ? 24 : 16).writePointer(addrlist);      // h_addr_list
    KEEP.push(name, addr, aliases, addrlist, he);
    return he;
}

function install_gethostbyname() {
    ['gethostbyname', 'gethostbyname2'].forEach(function (fn) {
        try {
            var p = libc_export(fn);
            if (p === null) { log('no ' + fn + ' export'); return; }
            Interceptor.attach(p, {
                onEnter: function (args) {
                    var n = args[0];
                    this.node = (n && !n.isNull()) ? n.readCString() : null;
                },
                onLeave: function (retval) {
                    if (this.node === null) return;
                    var needle = this.node.toLowerCase();
                    if (VERBOSE) log(fn + '("' + this.node + '")');
                    if (!ENABLED) return;
                    var isOld = OLD_HOSTS.some(function (h) { return needle.indexOf(h) !== -1; });
                    if (!isOld) return;
                    retval.replace(make_hostent(TARGET_IP));
                    log(fn + '("' + this.node + '") -> ' + TARGET_IP);
                }
            });
            log(fn + ' hook installed');
        } catch (e) {
            log(fn + ' hook FAILED: ' + e);
        }
    });
}

// int gethostbyname_r(name, hostent *ret, buf, buflen, hostent **result, int *err)
function install_gethostbyname_r() {
    try {
        var p = libc_export('gethostbyname_r');
        if (p === null) { log('no gethostbyname_r export'); return; }
        Interceptor.attach(p, {
            onEnter: function (args) {
                var n = args[0];
                this.node = (n && !n.isNull()) ? n.readCString() : null;
                this.result_ptr = args[4];
            },
            onLeave: function (retval) {
                if (this.node === null) return;
                var needle = this.node.toLowerCase();
                if (VERBOSE) log('gethostbyname_r("' + this.node + '")');
                if (!ENABLED) return;
                var isOld = OLD_HOSTS.some(function (h) { return needle.indexOf(h) !== -1; });
                if (!isOld || !this.result_ptr || this.result_ptr.isNull()) return;
                this.result_ptr.writePointer(make_hostent(TARGET_IP));
                retval.replace(0);
                log('gethostbyname_r("' + this.node + '") -> ' + TARGET_IP);
            }
        });
        log('gethostbyname_r hook installed');
    } catch (e) {
        log('gethostbyname_r hook FAILED: ' + e);
    }
}

// ---------------------------------------------------------------------------
// rpc interface
// ---------------------------------------------------------------------------
rpc.exports = {
    redirect: function (on) {
        ENABLED = !!on;
        log('redirect enabled=' + ENABLED);
        return ENABLED;
    },
    verbose: function (on) {
        VERBOSE = !!on;
        return VERBOSE;
    },
    setTarget: function (ip, port) {
        if (typeof ip === 'string' && ip.length > 0) TARGET_IP = ip;
        if (typeof port === 'number' && port > 0) TARGET_PORT = port;
        log('target = ' + TARGET_IP + ':' + TARGET_PORT);
        return TARGET_IP + ':' + TARGET_PORT;
    },
    diag: function () {
        return {
            enabled: ENABLED,
            targetIp: TARGET_IP,
            targetPort: TARGET_PORT,
            hits: HITS,
            last: LAST,
            oldHosts: OLD_HOSTS,
        };
    },
    stats: function () {
        return { hits: HITS, last: LAST };
    },
};

// ---------------------------------------------------------------------------
// socket frame capture (hex) for the game connection(s) we redirect
// ---------------------------------------------------------------------------
var CAPTURE_FDS = {};
function hexs(ptr, len) {
    try {
        var u = new Uint8Array(ptr.readByteArray(len));
        var s = '';
        for (var i = 0; i < u.length; i++) s += ('0' + u[i].toString(16)).slice(-2);
        return s;
    } catch (e) { return 'ERR'; }
}
function cap_io(name, dir, isWrite) {
    try {
        var p = libc_export(name);
        if (p === null) return;
        Interceptor.attach(p, {
            onEnter: function (a) { this.fd = a[0].toInt32(); this.buf = a[1]; this.len = a[2].toInt32(); },
            onLeave: function (rv) {
                if (!CAPTURE_FDS[this.fd]) return;
                var n = isWrite ? this.len : rv.toInt32();
                if (n > 0) log(dir + ' fd=' + this.fd + ' n=' + n + ' ' + hexs(this.buf, n));
            }
        });
    } catch (e) {}
}
function install_capture() {
    cap_io('send', 'TX', true);
    cap_io('write', 'TX', true);
    cap_io('sendto', 'TX', true);
    cap_io('recv', 'RX', false);
    cap_io('read', 'RX', false);
    cap_io('recvfrom', 'RX', false);   // Mono's System.Net uses recvfrom
    // drop the fd from the capture set when the socket closes, so a later
    // file that reuses the same fd number isn't dumped as hex (the earlier
    // 1 MB fr.log blowup from bundle reads)
    try {
        var cp = libc_export('close');
        if (cp !== null) {
            Interceptor.attach(cp, {
                onEnter: function (a) {
                    var fd = a[0].toInt32();
                    if (CAPTURE_FDS[fd]) delete CAPTURE_FDS[fd];
                }
            });
        }
    } catch (e) {}
    log('capture installed');
}

// ---------------------------------------------------------------------------
// file-open logger — shows exactly which Bundle/Scene file the loader opens
// ---------------------------------------------------------------------------
function install_open_log() {
    ['open', 'open64', 'openat', 'openat64', 'fopen', 'fopen64'].forEach(function (fn) {
        try {
            var p = libc_export(fn);
            if (p === null) return;
            var pathArg = (fn.indexOf('openat') === 0) ? 1 : 0;
            Interceptor.attach(p, {
                onEnter: function (args) {
                    try {
                        var a = args[pathArg];
                        if (a.isNull()) return;
                        var s = a.readCString();
                        if (s && /Bundle\/Scene|Bundle\/Data|DSJ_|CommonPrefab|ResData_UNITY4|UpdateInfo_UNITY4/i.test(s)) {
                            log('OPEN ' + s);
                        }
                    } catch (e) {}
                }
            });
        } catch (e) {}
    });
    log('open logger installed');
}

// ---------------------------------------------------------------------------
// go
// ---------------------------------------------------------------------------
log('atg_redirect loaded — target ' + TARGET_IP + ':' + TARGET_PORT);
install_getaddrinfo();
install_gethostbyname();
install_gethostbyname_r();
install_connect();
// install_open_log();  // debug: trace Bundle/Scene file opens
install_capture();   // debug: dump game protocol frames