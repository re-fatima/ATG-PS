#!/usr/bin/env python3
"""Audit protocol coverage: client tags vs server handlers/specs.

Reads:
  - research/notes/protocol_tags.json   ("tag_id" -> client message name)
  - server/protocol.py                  P constants, REQUEST_SPECS, RESPONSE_SPECS
  - server/handlers.py                  the Handlers.map tag -> handler body

Prints, per client tag:
  - whether the server registers a handler
  - whether it has request/response specs
  - the originating/consuming client Sproto classes when known

Use it to find gaps for Milestone 8: tags with a client class but no server
handler/spec, and server handlers/specs whose tag has no client class.
"""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.check_protocol_specs import load_client_types  # noqa: E402
from tools.check_protocol_specs import SERVER_INITIATED_REPLY  # noqa: E402

CLIENT_TYPES = load_client_types()

# Tags the server itself emits (not registered as client->server handlers):
# inverted RPCs where the SERVER pushes and the client replies.
SERVER_EMITTED = set()
for _n in SERVER_INITIATED_REPLY:
    import server.protocol as P

    for attr in dir(P):
        if attr.lower() == _n:
            SERVER_EMITTED.add(getattr(P, attr))
            break
PROTOCOL = ROOT / "server" / "protocol.py"
HANDLERS = ROOT / "server" / "handlers.py"
TAGS_JSON = ROOT / "research" / "notes" / "protocol_tags.json"
PROTOCOL_CS = ROOT / "research" / "decompiled" / "cs" / "Protocol.cs"

# Tags where the client registers SetResponse<...response>(tag): it expects a
# session-matched RPC reply carrying the response class on the SAME tag.
def response_registered_tags():
    import re
    out = set()
    for m in re.finditer(r"SetResponse<SprotoType\.\w+\.response>\((\d+)\)",
                         PROTOCOL_CS.read_text()):
        out.add(int(m.group(1)))
    return out


RESPONSE_REGISTERED = response_registered_tags()


def resolve_constants(path):
    """Parse a module and return {name: int} for all integer constants."""
    tree = ast.parse(path.read_text())
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and isinstance(node.value, ast.Constant):
                    if isinstance(node.value.value, int):
                        out[tgt.id] = node.value.value
    return out


def dict_body_entries(path, target_name):
    """Return [(key_constant_name, ...)] for an Assign target_name = {...}.
    Keys are the bare spec-constant names (VISITOR, ...)."""
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if (isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == target_name
                        for t in node.targets)
                and isinstance(node.value, ast.Dict)):
            return [k.id for k in node.value.keys if isinstance(k, ast.Name)]
    return []


def handler_tags(path):
    """Extract tags the Handlers.map registers: tags are either `P.NAME` or a
    dict literal `{P.A: h, ...}`. We pull every `P.NAME` that appears as a
    dict key inside the `self.map = {...}` assignment."""
    tree = ast.parse(path.read_text())
    tags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k in node.keys:
                # keys are attribute nodes P.SOMETHING or a Name P
                if isinstance(k, ast.Attribute) and isinstance(k.value, ast.Name):
                    if k.value.id == "P":
                        tags.add(k.attr)
                elif isinstance(k, ast.Call):  # e.g. P.X: ... (rare)
                    pass
    return tags


def main():
    tags_json = json.loads(TAGS_JSON.read_text())  # {"2": "visitor", ...}
    names_by_tag = {int(k): v for k, v in tags_json.items()}
    consts = resolve_constants(PROTOCOL)  # NAME -> int
    tag_by_name = {v: k for k, v in consts.items()}

    req_entries = dict_body_entries(PROTOCOL, "REQUEST_SPECS")
    rsp_entries = dict_body_entries(PROTOCOL, "RESPONSE_SPECS")
    req_tags = {consts[name] for name in req_entries if name in consts}
    rsp_tags = {consts[name] for name in rsp_entries if name in consts}
    spec_tags = req_tags | rsp_tags

    htags = {consts[n] for n in handler_tags(HANDLERS) if n in consts}

    def fmt_fields(fields):
        return ",".join("%d:%s" % (k, v) for k, v in sorted(fields.items()))

    rows = []  # (tag, name, has_handler, has_req_spec, has_rsp_spec,
    #            client_req_kind, client_rsp_kind)
    for tag in sorted(names_by_tag):
        name = names_by_tag[tag]
        ct = CLIENT_TYPES.get(name, {})
        creq = ct.get("request", {})
        crsp = ct.get("response", {})
        rows.append((tag, name, tag in htags, tag in req_tags, tag in rsp_tags,
                     creq, crsp))

    n_h = sum(1 for r in rows if r[2])
    n_creq = sum(1 for r in rows if r[5])
    n_crsp = sum(1 for r in rows if r[6])

    # Classify a tag missing a server inbound handler:
    treat_req = [r for r in rows if r[5] and not r[2]]
    missing_rpc = [r for r in treat_req if r[0] in RESPONSE_REGISTERED
                   and r[0] not in SERVER_EMITTED]
    missing_req_handlers = [r for r in treat_req if r[0] < 500
                            and r[0] not in RESPONSE_REGISTERED]
    client_pushes = [r for r in treat_req if r[0] >= 500
                     and r[0] not in RESPONSE_REGISTERED]
    no_class = [r for r in rows if not r[5] and not r[6]
                and r[0] not in RESPONSE_REGISTERED and not r[2]]

    print("=" * 100)
    print("PROTOCOL COVERAGE AUDIT")
    print("=" * 100)
    print("client tags (protocol_tags.json)          : %d" % len(names_by_tag))
    print("server handler tags                       : %d" % len(htags))
    print("server request-spec tags / response-specs : %d / %d" % (
        len(req_tags), len(rsp_tags)))
    print("client classes w/ request body            : %d" % n_creq)
    print("client classes w/ response body           : %d" % n_crsp)
    print("client SetResponse<...response>(tag) RPCs : %d" % len(RESPONSE_REGISTERED))
    print("  - RPC tags with server handler          : %d"
          % len(RESPONSE_REGISTERED & htags))
    print("  - RPC tags MISSING server handler       : %d"
          % len(RESPONSE_REGISTERED - htags))
    print("  missing RPC tags: %s" % ", ".join(
        "%d(%s)" % (r[0], r[1]) for r in sorted(missing_rpc)))
    print("client->server requests (<500) w/o handler: %d" % len(missing_req_handlers))
    print("server-push range (>=500) not sent by map : %d (mostly emitted from handler bodies)"
          % len(client_pushes))
    print("client tag with no body and no handler    : %d" % len(no_class))

    def dump(title, rows):
        print("\n--- %s (%d) ---" % (title, len(rows)))
        for tag, name, has_h, hr, hs, creq, crsp in rows:
            flag = "RPC" if tag in RESPONSE_REGISTERED else ""
            print("  %-5d %-36s %s req=%s resp=%s" % (
                tag, name, flag, fmt_fields(creq) or ".",
                fmt_fields(crsp) or "."))

    dump("RPC-response tags with NO server handler (implement these)",
         sorted(missing_rpc))
    dump("client->server request tags (<500) with NO handler",
         sorted(missing_req_handlers))
    dump("client tags with NO client body and NO server handler",
         sorted(no_class))

    # Handler-only / spec-only tags the client does not know.
    h_no_cl = sorted(htags - set(names_by_tag.keys()))
    sp_no_cl = sorted((req_tags | rsp_tags) - set(names_by_tag.keys()))
    if h_no_cl:
        print("\n--- server handler tags with NO client protocol class ---")
        for tag in h_no_cl:
            print("  %-5d %s" % (tag, tag_by_name.get(tag)))
    if sp_no_cl:
        print("\n--- server spec tags with NO client protocol class ---")
        for tag in sp_no_cl:
            print("  %-5d %s" % (tag, tag_by_name.get(tag)))

    # ---- write the markdown coverage report ----
    md = ROOT / "docs" / "PROTOCOL_COVERAGE.md"
    lines = []
    lines.append("# Protocol Coverage Report\n")
    lines.append("Auto-generated by `tools/audit_protocol_coverage.py`. "
                 "Ground truth: `analysis/SprotoType/*.cs`, "
                 "`research/notes/protocol_tags.json`.\n")
    lines.append("**Tags: client=%d, server handlers=%d, request specs=%d, "
                 "response specs=%d. Client `SetResponse` RPC tags: %d"
                 " (missing server handler: %d). Client->server requests (<500) "
                 "without handler: %d.**\n" % (
                     len(names_by_tag), len(htags), len(req_tags), len(rsp_tags),
                     len(RESPONSE_REGISTERED), len(RESPONSE_REGISTERED - htags),
                     len(missing_req_handlers)))
    lines.append("\n**Interpretation.** `RPC` = the client registers "
                 "`SetResponse<...response>(tag)` and expects a same-tag "
                 "session-matched reply carrying the response class. All other "
                 "tags are decoded with the `request` class: `ret_*`/`sync_*`/"
                 "`notice_*` tags are pushes; `aoi_*`/`npc_create` are server "
                 "broadcasts; sub-500 request tags are client->server calls "
                 "that get their answer on a different (normally `ret_*`) tag "
                 "or are client-only UI.\n")
    lines.append("| Tag | Message | Handler | ReqSpec | RespSpec | RPC | "
                 "Client req fields | Client resp fields |\n"
                 "|----|---------|---------|---------|----------|-----|"
                 "-------------------|--------------------|")
    for tag, name, has_h, hr, hs, creq, crsp in rows:
        lines.append("| %d | `%s` | %s | %s | %s | %s | `%s` | `%s` |" % (
            tag, name, "✔" if has_h else "–", "✔" if hr else "–",
            "✔" if hs else "–", "✔" if tag in RESPONSE_REGISTERED else "",
            fmt_fields(creq) or "", fmt_fields(crsp) or ""))
    lines.append("\n")
    # Gap sections
    def md_section(title, rs):
        if not rs:
            return ""
        out = ["\n## %s (%d)\n" % (title, len(rs)),
               "\n| Tag | Message | Client req | Client resp |\n"
               "|-----|---------|------------|-------------|"]
        for tag, name, _, _, _, creq, crsp in sorted(rs):
            out.append("| %d | `%s` | `%s` | `%s` |" % (
                tag, name, fmt_fields(creq), fmt_fields(crsp)))
        return "\n".join(out)
    lines.append(md_section(
        "Missing RPC handlers (client expects same-tag response class)",
        missing_rpc))
    lines.append(md_section(
        "Client->server requests (<500) without server handler",
        missing_req_handlers))
    md.write_text("\n".join(lines))
    print("\nwrote %s" % md)

    sys.exit(0)


if __name__ == "__main__":
    main()