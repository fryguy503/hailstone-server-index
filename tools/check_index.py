#!/usr/bin/env python3
"""Checks hailstone-server-index.txt against the rules Hailstone's parser applies, and a few more for listings.

Usage: tools/check_index.py [path] [--addon-index PATH] [--no-network]

Prints each problem as <file>:<line>: <problem> and exits 1, or prints "N servers" and exits 0. The signature line's
shape is checked, but not the signature itself (tools/sign.sh does that).
"""

import argparse
import ipaddress
import os
import re
import sys
import urllib.request

ADDON_INDEX_URL = ("https://raw.githubusercontent.com/projecthailstone/hailstone-addon-index/HEAD/"
                   "hailstone-addon-index.txt")

MAX_FILE_BYTES = 256 * 1024
MAX_SERVERS = 1000
MAX_ADDONS = 16
MAX_NAME_BYTES = 64
MAX_DESC_CHARS = 200
MAX_DESC_BYTES = 800
MAX_URL_BYTES = 200

ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
HOST_RE = re.compile(r"[A-Za-z0-9.-]{1,253}")
ADDON_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
DIGITS_RE = re.compile(r"[0-9]+")
SIGNATURE_RE = re.compile(r"signature [0-9a-fA-F]{128}")

# Addresses players outside the owner's own network can't reach. Listings are for public servers.
PRIVATE_NETS = [ipaddress.ip_network(n) for n in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16")]


def has_control(text):
    return any(ord(c) < 0x20 or ord(c) == 0x7F for c in text)


def rest_of_line(line, skip):
    """The line after its first `skip` fields, trimmed."""
    rest = line.lstrip(" ")
    for _ in range(skip):
        cut = rest.find(" ")
        if cut < 0:
            return ""
        rest = rest[cut:].lstrip(" ")
    return rest.strip(" ")


def is_private_host(host):
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(address in net for net in PRIVATE_NETS)


def check(data, addon_names=None):
    """Checks the index's bytes. addon_names is a set of lower-case names from the add-on index, or None to skip that
    check. Returns (problems, server count); each problem is (line number, text)."""
    problems = []

    def bad(line_no, text):
        problems.append((line_no, text))

    if len(data) > MAX_FILE_BYTES:
        bad(0, f"the file is {len(data)} bytes; at most {MAX_FILE_BYTES}")
        return problems, 0
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        bad(text_line_of(data, e.start), "not UTF-8")
        return problems, 0

    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    servers = {}       # id -> {"line", "name", "desc", "discord", "web", "addons"}
    order = []
    seen_header = False
    seen_serial = False
    signature_line = 0
    endpoints = {}     # (host lower, port) -> id

    for line_no, line in enumerate(lines, 1):
        if line.endswith("\r"):
            line = line[:-1]
        fields = [f for f in line.split(" ") if f]
        if not fields or fields[0].startswith("#"):
            continue
        kind = fields[0]

        if signature_line:
            bad(line_no, f"a record after the signature line (line {signature_line}); the signature must be last")
            continue

        if not seen_header:
            if kind != "hailstone-server-index":
                bad(line_no, "the first record must be 'hailstone-server-index 1'")
                return problems, 0
            if len(fields) != 2 or not DIGITS_RE.fullmatch(fields[1]):
                bad(line_no, "the header must be exactly 'hailstone-server-index 1'")
                return problems, 0
            if int(fields[1]) != 1:
                bad(line_no, f"index kind {fields[1]} is newer than this checker knows (1)")
                return problems, 0
            seen_header = True
            continue

        if kind == "hailstone-server-index":
            bad(line_no, "a second header")
        elif kind == "serial":
            if seen_serial:
                bad(line_no, "a second serial")
            seen_serial = True
            if len(fields) != 2 or not DIGITS_RE.fullmatch(fields[1]) \
                    or not 0 < int(fields[1]) < 2 ** 64:
                bad(line_no, "serial must be one decimal number from 1 to 18446744073709551615")
        elif kind == "signature":
            if not SIGNATURE_RE.fullmatch(line):
                bad(line_no, "signature must be 'signature ' and 128 hex digits, alone on the line")
            signature_line = line_no
        elif kind == "server":
            check_server(fields, line_no, bad, servers, order, endpoints)
        elif kind in ("name", "desc", "discord", "web", "addon"):
            if len(fields) < 2:
                bad(line_no, f"{kind} needs a server id")
                continue
            server = servers.get(fields[1])
            if server is None:
                bad(line_no, f"{kind} for '{fields[1]}', which has no server line above it")
                continue
            if kind == "name":
                check_name(line, line_no, bad, server)
            elif kind == "desc":
                check_desc(line, line_no, bad, server)
            elif kind in ("discord", "web"):
                check_url(kind, fields, line_no, bad, server)
            else:
                check_addon(fields, line_no, bad, server, addon_names)
        # Any other record is for a later version of the client, which skips it.

    if not seen_header:
        bad(0, "no 'hailstone-server-index 1' header")
        return problems, 0

    for server_id in order:
        server = servers[server_id]
        if server["name"] is None:
            bad(server["line"], f"server '{server_id}' has no name line")
        if server["desc"] is None:
            bad(server["line"], f"server '{server_id}' has no desc line")

    problems.sort(key=lambda p: p[0])
    return problems, len(order)


def text_line_of(data, offset):
    return data.count(b"\n", 0, offset) + 1


def check_server(fields, line_no, bad, servers, order, endpoints):
    if len(fields) != 4:
        bad(line_no, "server must be 'server <id> <host> <port>'")
        return
    server_id, host, port = fields[1:]
    ok = True
    if not ID_RE.fullmatch(server_id):
        bad(line_no, f"server id '{server_id}': 1-32 of a-z, 0-9 and '-', starting with a letter or digit")
        ok = False
    elif server_id in servers:
        bad(line_no, f"server '{server_id}' is already listed on line {servers[server_id]['line']}")
        return
    if not HOST_RE.fullmatch(host):
        bad(line_no, f"host '{host}': 1-253 letters, digits, '-' and '.'")
        ok = False
    elif is_private_host(host):
        bad(line_no, f"host '{host}' is a private or local address; list a public one")
    if not DIGITS_RE.fullmatch(port) or not 1 <= int(port) <= 65535:
        bad(line_no, f"port '{port}': a number from 1 to 65535")
        ok = False
    if not ok:
        return
    if len(order) >= MAX_SERVERS:
        bad(line_no, f"more than {MAX_SERVERS} servers")
        return
    endpoint = (host.lower(), int(port))
    if endpoint in endpoints:
        bad(line_no, f"{host}:{port} is already listed as '{endpoints[endpoint]}'")
    else:
        endpoints[endpoint] = server_id
    servers[server_id] = {"line": line_no, "name": None, "desc": None, "discord": None, "web": None,
                          "addons": {}}
    order.append(server_id)


def check_name(line, line_no, bad, server):
    if server["name"] is not None:
        bad(line_no, f"a second name (the first is on line {server['name']})")
        return
    server["name"] = line_no
    name = rest_of_line(line, 2)
    size = len(name.encode("utf-8"))
    if not 1 <= size <= MAX_NAME_BYTES:
        bad(line_no, f"name is {size} bytes; 1-{MAX_NAME_BYTES}")
    if has_control(name):
        bad(line_no, "name has a control character")


def check_desc(line, line_no, bad, server):
    if server["desc"] is not None:
        bad(line_no, f"a second desc (the first is on line {server['desc']})")
        return
    server["desc"] = line_no
    desc = rest_of_line(line, 2)
    chars = len(desc)
    size = len(desc.encode("utf-8"))
    if not 1 <= chars <= MAX_DESC_CHARS:
        bad(line_no, f"desc is {chars} characters; 1-{MAX_DESC_CHARS}")
    elif size > MAX_DESC_BYTES:
        bad(line_no, f"desc is {size} bytes; at most {MAX_DESC_BYTES}")
    if has_control(desc):
        bad(line_no, "desc has a control character")


def check_url(kind, fields, line_no, bad, server):
    if server[kind] is not None:
        bad(line_no, f"a second {kind} (the first is on line {server[kind]})")
        return
    server[kind] = line_no
    if len(fields) != 3:
        bad(line_no, f"{kind} must be '{kind} <id> <https url>' with nothing after the url")
        return
    url = fields[2]
    if not url.startswith("https://") or len(url) <= len("https://"):
        bad(line_no, f"{kind} must be an https:// address")
    elif len(url.encode("utf-8")) > MAX_URL_BYTES:
        bad(line_no, f"{kind} is longer than {MAX_URL_BYTES} bytes")
    elif has_control(url):
        bad(line_no, f"{kind} has a control character")


def check_addon(fields, line_no, bad, server, addon_names):
    if len(fields) != 4:
        bad(line_no, "addon must be 'addon <id> <add-on name> required|recommended'")
        return
    name, mode = fields[2], fields[3]
    if not ADDON_RE.fullmatch(name):
        bad(line_no, f"add-on name '{name}': 1-32 letters, digits, '-' and '_', starting with a letter or digit")
        return
    if mode not in ("required", "recommended"):
        bad(line_no, f"add-on mode '{mode}': 'required' or 'recommended'")
        return
    key = name.lower()
    if key in server["addons"]:
        bad(line_no, f"add-on '{name}' is already listed for this server on line {server['addons'][key]}")
        return
    if len(server["addons"]) >= MAX_ADDONS:
        bad(line_no, f"more than {MAX_ADDONS} add-ons for one server")
        return
    server["addons"][key] = line_no
    if addon_names is not None and key not in addon_names:
        bad(line_no, f"add-on '{name}' is not in hailstone-addon-index.txt; list it there first")


def parse_addon_index(text):
    names = set()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == "addon":
            names.add(fields[1].lower())
    return names


def load_addon_names(path, network):
    """The add-on index's names, or None (with a warning) when it can't be read."""
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                return parse_addon_index(f.read())
        except OSError as e:
            print(f"warning: can't read {path} ({e}); add-on names not checked", file=sys.stderr)
            return None
    if not network:
        return None
    try:
        with urllib.request.urlopen(ADDON_INDEX_URL, timeout=15) as response:
            return parse_addon_index(response.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001 - any failure to fetch only skips the check
        print(f"warning: can't fetch the add-on index ({e}); add-on names not checked", file=sys.stderr)
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check hailstone-server-index.txt.")
    parser.add_argument("path", nargs="?", default="hailstone-server-index.txt")
    parser.add_argument("--addon-index", metavar="PATH", help="a local hailstone-addon-index.txt instead of GitHub's")
    parser.add_argument("--no-network", action="store_true", help="don't fetch the add-on index")
    args = parser.parse_args(argv)

    try:
        with open(args.path, "rb") as f:
            data = f.read()
    except OSError as e:
        print(f"{args.path}: {e}", file=sys.stderr)
        return 1

    problems, count = check(data, load_addon_names(args.addon_index, not args.no_network))
    name = os.path.basename(args.path)
    for line_no, text in problems:
        print(f"{name}:{line_no}: {text}")
    if problems:
        return 1
    print(f"{count} server" if count == 1 else f"{count} servers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
