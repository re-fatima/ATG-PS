#!/usr/bin/env python3
"""Cross-check server REQUEST_SPECS / RESPONSE_SPECS against the decompiled
client SprotoType classes in analysis/SprotoType/*.cs.

The client request/response field types are ground truth: every tag our server
sends or expects must match what the Unity client reads/writes, or frames get
silently dropped (a wrong type raises SprotoError during decode).
"""

import re
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import protocol as P  # noqa: E402

SPROTO_DIR = ROOT / "analysis" / "SprotoType"

FIELD_RE = re.compile(r'if \(num == (\d+)\)|case (\d+)\s*:')
READ_RE = re.compile(r'deserialize\.(read_\w+)(?:<([^>]+)>)?\(')
CLASS_BEGIN_RE = re.compile(
    r'public class (request|response) : SprotoTypeBase\b')

# deserialize readter method -> our spec kind
KIND_OF = {
    "read_integer": "i",
    "read_string": "s",
    "read_boolean": "b",
    "read_obj": "o",
    "read_obj_list": "oa",
    "read_ia": "ia",
    "read_integer_list": "ia",
    "read_sa": "sa",
    "read_string_list": "sa",
    "read_oa": "oa",
    "read_array": "oa",
    "read_map": "oa",
}


def class_bodies(text):
    """Yield (class_name, body) for each nested request/response class using
    brace matching, so property/method braces don't truncate the body."""
    out = []
    for m in CLASS_BEGIN_RE.finditer(text):
        brace = text.find("{", m.end())
        if brace == -1:
            continue
        depth = 0
        for i in range(brace, len(text)):
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    out.append((m.group(1), text[brace + 1:i]))
                    break
    return out


def field_types(body):
    """Return {field: kind} for a request/response class body."""
    fields = {}
    markers = []
    for m in FIELD_RE.finditer(body):
        tag = int(m.group(1) or m.group(2))
        markers.append((m.start(), tag))
    reads = []
    for m in READ_RE.finditer(body):
        method = m.group(1)
        if method == "read_unknow_data":
            continue
        reads.append((m.start(), method, m.group(2)))
    for i, (pos, tag) in enumerate(markers):
        nxt = markers[i + 1][0] if i + 1 < len(markers) else len(body)
        first = None
        for rpos, method, targ in reads:
            if pos < rpos < nxt:
                # read_obj<X>/read_map<X> become 'o'/'oa'
                first = ("oa" if method == "read_map"
                         else KIND_OF.get(method, method))
                break
        if first is None:
            continue  # field marker with no read call (should not happen)
        fields[tag] = first
    return fields





def load_client_types():
    """name -> {'request': {f: kind}, 'response': {f: kind}}"""
    out = {}
    for path in sorted(SPROTO_DIR.glob("*.cs")):
        text = path.read_text(encoding="utf-8", errors="replace")
        name = path.stem
        entry = {}
        for cname, body in class_bodies(text):
            entry[cname] = field_types(body)
        out[name] = entry
    return out


def name_map():
    """tag value -> P constant name (first one wins)."""
    rev = {}
    for attr in dir(P):
        if attr.startswith("_") or attr.startswith("CONTAINER_"):
            # CONTAINER_* are the item-container ENUM, not protocol tags, and
            # would shadow the real tags 2/3/4 (visitor/verfiy/login).
            continue
        val = getattr(P, attr)
        if isinstance(val, int):
            rev.setdefault(val, attr)
    return rev


# messages the server initiates and the client replies to: the roles are
# inverted from a normal RPC (the server sends its request-class shape and
# the client answers with its response class, e.g. sync_skill_info tag 540).
SERVER_INITIATED_REPLY = frozenset({"sync_skill_info"})

# decompiled SprotoType stems whose spelling differs from the Protocol.cs
# constant (original-client typos). A client type is covered when a spec
# exists under the constant name; these aliases bridge the spelling gap so
# already-specified messages are not miscounted as uncovered (e.g. tag 246
# ENTER_SURVIVE_BATTLE has {0:s,1:i,2:i} but the class is enter_survive_batttle).
NAME_ALIASES = {
    "enter_survive_batttle": "enter_survive_battle",
    "enter_scuffle_batttle": "enter_scuffle_battle",
    # tag 293's wire type is the shared guild_star base (req_guild_star is
    # only a Protocol.cs empty tag holder for it; the star fields ID/state
    # live on guild_star).
    "guild_star": "req_guild_star",
}
# reverse: constant spelling -> decompiled stem (for the NO-CLIENT-TYPE lookup)
ALT_NAMES = {v: k for k, v in NAME_ALIASES.items()}

# messages whose protocol class carries no typed body in the dumped sources
# (Protocol.cs defines them but no SprotoType/*.cs was recovered); empty
# request/response specs are expected and decode fine (no fields to desync).
EMPTY_BODY = frozenset({"map_ready"})


def main():
    client = load_client_types()
    rev = name_map()

    def check(specs, label):
        print("=" * 74)
        print(label, "(%d tagged messages)" % len(specs))
        print("=" * 74)
        issues = 0
        for tag, spec in sorted(specs.items()):
            name = rev.get(tag)
            cname = name.lower() if name else str(tag)
            cname = ALT_NAMES.get(cname, cname)
            ct = client.get(cname)
            want_dir = "request" if specs is P.REQUEST_SPECS else "response"
            if spec is None:
                print("  NO-REPLY     tag %-5d %s  (server emits a push burst,"
                      " never a %s frame)" % (tag, name, want_dir))
                continue
            if ct is None:
                if cname not in EMPTY_BODY or spec:
                    print("  NO-CLIENT-TYPE  tag %-5d %s  spec=%s"
                          % (tag, name, spec))
                continue
            # REQUEST_SPECS must match the client's request class. Server
            # responses usually match the client's response class, but pushes
            # are decoded against the request class (the client registers
            # SetRequest<> for the push and answers with SetResponse<>), so a
            # response spec is OK if either client class is compatible.
            want_dir = "request" if specs is P.REQUEST_SPECS else "response"
            # hard for C2S requests and for replies whose client type defines
            # a response class; one-way pushes (request class only) are a
            # shape audit, not a decode-breaking check.
            hard = want_dir == "request" or "response" in ct
            if want_dir == "response":
                candidates = [d for d in ("response", "request") if d in ct]
            elif cname in SERVER_INITIATED_REPLY:
                # the server pushes the request class and the client answers
                # with its response class, so the server's REQUEST_SPECS is
                # the client's response shape (e.g. sync_skill_info tag 540).
                candidates = [d for d in ("response",) if d in ct]
            else:
                candidates = [d for d in ("request",) if d in ct]
            if not candidates:
                if ct:
                    print("  NO-%s-CLASS  tag %-5d %s" %
                          (want_dir.upper(), tag, name))
                continue

            def diff(ckind):
                cfields = set(ckind)
                sfields = set(spec)
                missing = cfields - sfields   # client reads but spec lacks
                extra = sfields - cfields     # spec has but client lacks
                # a wire-type mismatch at a tag both sides read is what makes
                # sproto desync and drops the frame — the real bug to catch.
                bad = [(f, ckind[f], spec[f])
                       for f in cfields & sfields
                       if ckind[f] != "read_unknow_data"
                       and ckind[f] != spec[f]
                       and not (ckind[f] == "i" and spec[f] == "i")]
                return bad, missing, extra

            findings = None
            ok_dir = None
            for d in candidates:
                bad, missing, extra = diff(ct[d])
                if not bad:
                    ok_dir = d
                    if (want_dir == "request" and missing and hard
                            and name not in ("VISITOR", "VERFIY", "LOGIN")):
                        # client sends fields we decode heuristically; note it
                        print("  INFO     %-28s [%s] client sends %s "
                              "(spec %s)"
                              % (name, want_dir,
                                 {f: ct[d][f] for f in sorted(missing)},
                                 spec))
                    break
                findings = findings or (d, bad, missing, extra)
            if ok_dir is None:
                d, bad, missing, extra = findings
                label = "MISMATCH" if hard else "INFO   "
                if hard:
                    issues += 1
                print("  %s  %-28s [%s] spec=%s%s"
                      % (label, name, want_dir, spec,
                         "" if hard else " (one-way push shape audit)"))
                for f, c, s in sorted(bad):
                    print("      field %d: client=%s but spec=%s"
                          % (f, c, s))
        return issues

    total = 0
    total += check(P.REQUEST_SPECS, "REQUEST_SPECS (client -> server)")
    total += check(P.RESPONSE_SPECS, "RESPONSE_SPECS (server -> client)")

    # reverse direction: client types with no spec entry at all
    known = set()
    for specs in (P.REQUEST_SPECS, P.RESPONSE_SPECS):
        for tag in specs:
            name = rev.get(tag)
            if name:
                known.add(name.lower())
    print("=" * 74)
    print("CLIENT SprotoType classes with NO spec entry:")
    uncovered = 0
    for name, entry in sorted(client.items()):
        if name in known or NAME_ALIASES.get(name) in known:
            continue
        # Structural types (shared gameitem/team/attribute/... sub-objects)
        # carry no request/response wire classes of their own — they ride
        # inside other messages and are not top-level protocol tags.
        if not entry:
            continue
        req_fields = ",".join("%d:%s" % (f, entry["request"][f])
                              for f in sorted(entry.get("request", {})))
        rsp_fields = ",".join("%d:%s" % (f, entry["response"][f])
                              for f in sorted(entry.get("response", {})))
        uncovered += 1
        print("  %-32s req=%s rsp=%s" % (name, req_fields or "-", rsp_fields or "-"))
    print("uncovered client types: %d" % uncovered)

    print("=" * 74)
    print("total issues: %d" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())