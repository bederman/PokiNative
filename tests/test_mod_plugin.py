import errno
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import mod_plugin


class Done:
    returncode = 0

    def __init__(self, stdout=""):
        self.stdout = stdout


class ModPluginLinuxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_running_linux_executable_counts_as_locked(self):
        exe = self.dir / "karpur"
        exe.write_bytes(b"")
        busy = OSError(errno.ETXTBSY, "Text file busy")
        with patch("builtins.open", side_effect=busy):
            self.assertTrue(mod_plugin.locked(exe))

    def test_linux_build_uses_the_toolchain_of_setup_build(self):
        zig = self.dir / "zig"
        zig.write_bytes(b"")
        calls = []
        with patch.object(mod_plugin, "WIN", False), patch.object(mod_plugin, "EXE", "karpur"), \
                patch.object(mod_plugin.setup_build, "ZIG", zig), \
                patch.object(mod_plugin, "locked", return_value=False), \
                patch.object(mod_plugin, "included_sources", return_value=[]), \
                patch.object(mod_plugin, "run", side_effect=lambda cmd, **kw: calls.append((cmd, kw))):
            exe = mod_plugin.build()
        cmd, kw = calls[0]
        self.assertEqual(exe.name, "karpur")
        self.assertIn("--toolchain", [str(c) for c in cmd])
        self.assertEqual(kw["env"]["KARPUR_PORTABLE_ZIG"], "1")
        self.assertNotIn("KARPUR_UCRT", kw["env"])

    def test_running_game_links_karpur_new_with_its_own_response_file(self):
        game = self.dir / "build" / "game"
        game.mkdir(parents=True)
        link = ("clang -fuse-ld=lld @build/game/karpur.rsp -lSDL3 -o build/game/karpur\n")
        query = ("build/game/karpur:\n  input: link\n    build/game/obj/a.o\n    build/game/obj/b.o\n"
                 "    | runtime/x.h\n  outputs:\n")
        seen = {}

        def fake_run(cmd, **kw):
            if kw.get("shell"):
                seen["link"] = cmd
                seen["rsp"] = (game / "karpur-new.rsp").read_text()
                return Done()
            seen.setdefault("targets", []).append(cmd[-1])
            return Done(link if "commands" in cmd else query)

        with patch.object(mod_plugin, "WIN", False), patch.object(mod_plugin, "EXE", "karpur"), \
                patch.object(mod_plugin, "GAME", game), patch.object(mod_plugin, "ROOT", self.dir), \
                patch.object(mod_plugin.setup_build, "ZIG", self.dir / "no-zig"), \
                patch.object(mod_plugin, "locked", return_value=True), \
                patch.object(mod_plugin, "included_sources", return_value=[]), \
                patch.object(mod_plugin, "run"), \
                patch.object(mod_plugin, "subprocess", SimpleNamespace(run=fake_run)):
            exe = mod_plugin.build()
        self.assertEqual(exe, game / "karpur-new")
        self.assertEqual(seen["targets"], ["build/game/karpur", "build/game/karpur"])
        self.assertIn("@build/game/karpur-new.rsp", seen["link"])
        self.assertIn("-o build/game/karpur-new", seen["link"])
        self.assertEqual(seen["rsp"], "build/game/obj/a.o\nbuild/game/obj/b.o\n")
        self.assertFalse((game / "karpur-new.rsp").exists())


if __name__ == "__main__":
    unittest.main()
