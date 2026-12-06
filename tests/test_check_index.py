"""Tests for tools/check_index.py. Run: python3 -m unittest discover -s tests"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "check_index.py")

spec = importlib.util.spec_from_file_location("check_index", TOOL)
check_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_index)

ADDONS = {"exampleserver", "dpsmeter"}

VALID = """hailstone-server-index 1
serial 1796497446
# A comment.

server  example-eq play.example.org 5999
name    example-eq Example EQ
desc    example-eq A classic-era server with a custom zone or two.
discord example-eq https://discord.example.org/invite
web     example-eq https://example.org
addon   example-eq exampleserver required
addon   example-eq dpsmeter recommended

server  other 203.0.113.7 5998
name    other Other Server
desc    other Another made-up server.
"""


def run(text, addons=ADDONS):
    return check_index.check(text.encode("utf-8"), addons)


def with_lines(*lines):
    return "hailstone-server-index 1\n" + "".join(line + "\n" for line in lines)


def block(server_id="a", host="a.example.org", port="5999"):
    return [f"server {server_id} {host} {port}", f"name {server_id} A", f"desc {server_id} A server."]


class CheckIndexTest(unittest.TestCase):
    def assert_ok(self, text, count=None, addons=ADDONS):
        problems, n = run(text, addons)
        self.assertEqual(problems, [])
        if count is not None:
            self.assertEqual(n, count)

    def assert_refused(self, text, fragment, addons=ADDONS):
        problems, _ = run(text, addons)
        self.assertTrue(problems, "expected a problem")
        self.assertTrue(any(fragment in p[1] for p in problems), problems)

    def test_valid_example(self):
        self.assert_ok(VALID, 2)

    def test_crlf_tolerated(self):
        self.assert_ok(VALID.replace("\n", "\r\n"), 2)

    def test_empty_index(self):
        self.assert_ok("hailstone-server-index 1\n", 0)

    def test_bad_header(self):
        self.assert_refused("hailstone-addon-index 1\n", "first record")
        self.assert_refused("hailstone-server-index 1 extra\n", "exactly")
        self.assert_refused("serial 5\nhailstone-server-index 1\n", "first record")

    def test_newer_kind(self):
        self.assert_refused("hailstone-server-index 2\n", "newer")

    def test_bad_id(self):
        for bad_id in ("Upper", "-dash", "under_score", "a" * 33):
            self.assert_refused(with_lines(*block(server_id=bad_id)), "server id")

    def test_repeated_id(self):
        self.assert_refused(with_lines(*block(), *block(host="b.example.org")), "already listed")

    def test_bad_host(self):
        self.assert_refused(with_lines(*block(host="a_b.example.org")), "host")

    def test_bad_port(self):
        for port in ("0", "65536", "59x", "-1"):
            self.assert_refused(with_lines(*block(port=port)), "port")
        self.assert_refused(with_lines("server a a.example.org 5999 extra", "name a A", "desc a A."), "server must")

    def test_record_before_its_server(self):
        self.assert_refused(with_lines("name a A", *block()), "no server line above")

    def test_missing_name(self):
        self.assert_refused(with_lines("server a a.example.org 5999", "desc a A server."), "no name")

    def test_repeated_name(self):
        self.assert_refused(with_lines(*block(), "name a B"), "second name")

    def test_name_too_long(self):
        self.assert_refused(with_lines("server a a.example.org 5999", "name a " + "x" * 65, "desc a A."), "name is")

    def test_missing_desc(self):
        self.assert_refused(with_lines("server a a.example.org 5999", "name a A"), "no desc")

    def test_repeated_desc(self):
        self.assert_refused(with_lines(*block(), "desc a Again."), "second desc")

    def test_desc_length_in_code_points(self):
        base = ["server a a.example.org 5999", "name a A"]
        self.assert_refused(with_lines(*base, "desc a " + "x" * 201), "200")
        # 200 three-byte code points: 600 bytes, allowed.
        self.assert_ok(with_lines(*base, "desc a " + "é€" * 100), 1)
        self.assert_ok(with_lines(*base, "desc a " + "€" * 200), 1)

    def test_control_character(self):
        self.assert_refused(with_lines("server a a.example.org 5999", "name a A\tB", "desc a A."), "control")

    def test_non_https_url(self):
        self.assert_refused(with_lines(*block(), "web a http://example.org"), "https://")
        self.assert_refused(with_lines(*block(), "discord a https://"), "https://")

    def test_url_with_trailing_text(self):
        self.assert_refused(with_lines(*block(), "web a https://example.org more"), "nothing after")

    def test_repeated_url(self):
        self.assert_refused(with_lines(*block(), "web a https://example.org", "web a https://example.org/b"),
                            "second web")

    def test_bad_addon_mode(self):
        self.assert_refused(with_lines(*block(), "addon a dpsmeter optional"), "mode")
        self.assert_refused(with_lines(*block(), "addon a dpsmeter required extra"), "addon must")

    def test_repeated_addon(self):
        self.assert_refused(with_lines(*block(), "addon a dpsmeter required", "addon a DPSmeter recommended"),
                            "already listed")

    def test_addon_not_in_addon_index(self):
        text = with_lines(*block(), "addon a nosuchaddon required")
        self.assert_refused(text, "not in hailstone-addon-index")
        self.assert_ok(text, 1, addons=None)  # check skipped

    def test_addon_index_local_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            addon_index = os.path.join(tmp, "hailstone-addon-index.txt")
            with open(addon_index, "w", encoding="utf-8") as f:
                f.write("hailstone-addon-index 1\naddon dpsmeter projecthailstone/hailstone-dpsmeter " + "0" * 64 + "\n")
            index = os.path.join(tmp, "hailstone-server-index.txt")

            def tool(addon):
                with open(index, "w", encoding="utf-8") as f:
                    f.write(with_lines(*block(), f"addon a {addon} required"))
                return subprocess.run([sys.executable, TOOL, index, "--addon-index", addon_index],
                                      capture_output=True, text=True)

            result = tool("dpsmeter")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), "1 server")
            result = tool("nosuchaddon")
            self.assertEqual(result.returncode, 1)
            self.assertIn("hailstone-server-index.txt:5: add-on 'nosuchaddon'", result.stdout)

    def test_duplicate_host_port(self):
        self.assert_refused(with_lines(*block("a", "Play.example.org"), *block("b", "play.EXAMPLE.org")),
                            "already listed as 'a'")
        self.assert_ok(with_lines(*block("a", "play.example.org", "5999"), *block("b", "play.example.org", "5998")))

    def test_private_address(self):
        for host in ("10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.12.72", "127.0.0.1", "169.254.1.1",
                     "localhost", "LocalHost"):
            self.assert_refused(with_lines(*block(host=host)), "private")
        self.assert_ok(with_lines(*block(host="172.32.0.1")))

    def test_unknown_record_skipped(self):
        self.assert_ok(with_lines(*block(), "banner a something for later", "future x y z"), 1)

    def test_comment_skipped(self):
        self.assert_ok(with_lines("#no space", "   # indented", "", *block()), 1)

    def test_serial(self):
        self.assert_refused(with_lines("serial 0"), "serial")
        self.assert_refused(with_lines("serial 18446744073709551616"), "serial")
        self.assert_refused(with_lines("serial 5", "serial 6"), "second serial")

    def test_signature_line_shape(self):
        good = "signature " + "ab" * 64
        self.assert_ok(VALID + good + "\n", 2)
        self.assert_refused(VALID + "signature " + "ab" * 63 + "\n", "128 hex")
        self.assert_refused(VALID + good + " extra\n", "128 hex")
        self.assert_refused(VALID + "signature " + "zz" * 64 + "\n", "128 hex")
        self.assert_refused(VALID + good + "\n" + "\n".join(block("late", "late.example.org")) + "\n",
                            "after the signature")

    def test_file_too_large(self):
        self.assert_refused("hailstone-server-index 1\n" + "#" * (256 * 1024), "bytes")

    def test_not_utf8(self):
        problems, _ = check_index.check(b"hailstone-server-index 1\nserver a \xff 1\n", ADDONS)
        self.assertEqual(problems, [(2, "not UTF-8")])

    def test_committed_file(self):
        result = subprocess.run([sys.executable, TOOL, "--no-network",
                                 os.path.join(HERE, "..", "hailstone-server-index.txt")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
