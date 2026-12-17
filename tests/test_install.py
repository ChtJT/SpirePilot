import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from spirepilot import install, runtime


class InstallTests(unittest.TestCase):
    def test_steam_install_reports_build_and_branch_without_private_fields(self):
        folder = self.root / "steamapps"
        folder.mkdir()
        data = folder / "common" / "game"
        manifest = folder / "appmanifest_2868840.acf"
        self.assertEqual(install.steam_build(data), {})
        manifest.write_text('"appid" "2868840"\n"LastOwner" "999"\n"buildid" "123"\n'
                            '"TargetBuildID" "456"\n"BetaKey" "public-beta"', encoding="utf8")
        self.assertEqual(install.steam_build(data), {"build": "123", "branch": "public-beta"})
        manifest.write_text('"appid" "12" "buildid" "123"', encoding="utf8")
        self.assertEqual(install.steam_build(data), {})

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = patch.dict(os.environ, STS2_DIR="", SPIREPILOT_RUNTIME="auto")
        self.env.start()
        self.addCleanup(self.env.stop)

    def game(self, root, name):
        data = root / name
        data.mkdir(parents=True)
        for filename in ("sts2.dll", "GodotSharp.dll"):
            (data / filename).touch()
        pack = root / "Slay the Spire 2.pck"
        pack.touch()
        return data, pack

    def test_external_steam_library(self):
        library = self.root / "Steam Library 外置"
        cfg = self.root / "steamapps/libraryfolders.vdf"
        cfg.parent.mkdir()
        escaped = str(library).replace(chr(92), chr(92)*2)
        cfg.write_text(f'"path"  "{escaped}"', encoding="utf8")
        expected = self.game(library / "steamapps/common" / install.TITLE, "data_sts2_windows_x86_64")
        with patch.object(install, "steam_roots", return_value=[self.root]):
            self.assertEqual(install.locate(), expected)
        self.assertEqual(install.locate(expected[0]), expected)
        self.assertEqual(runtime.library(expected[0], "win32").name, "coreclr.dll")

    def test_steam_escaped_drive(self):
        cfg = self.root / "steamapps/libraryfolders.vdf"
        cfg.parent.mkdir()
        cfg.write_text(r'"path" "D:\\Games\\Steam"', encoding="utf8")
        self.assertEqual(list(install.libraries(self.root))[-1], Path(r"D:\Games\Steam"))

    def test_apple_bundle_and_architecture(self):
        app = self.root / "SlayTheSpire2.app"
        resources = app / "Contents/Resources"
        arm = self.game(resources, "data_sts2_macos_arm64")
        intel = self.game(resources, "data_sts2_macos_x86_64")
        for machine, expected in (("arm64", arm), ("x86_64", intel)):
            with patch("platform.machine", return_value=machine):
                self.assertEqual(install.locate(app), expected)
                self.assertEqual(install.locate(self.root), expected)
        self.assertEqual(runtime.library(arm[0], "darwin").name, "libcoreclr.dylib")

    def test_requires_local_files(self):
        data, pack = self.game(self.root, "data_sts2_windows_x86_64")
        pack.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "--game"):
            install.locate(data)

    def test_portable_requires_complete_matching_adapter(self):
        data, pack = self.game(self.root, "data_sts2_windows_x86_64")
        runtime.library(data).touch()
        tmp = self.root / "temp"
        tmp.mkdir()
        info = {"source": install.source_digest()}
        for name in install.ASSEMBLIES:
            (tmp / name).write_bytes(b"test")
            info[name] = hashlib.sha256(b"test").hexdigest()
        (tmp / "build.json").write_text(json.dumps(info), encoding="utf8")
        with patch.object(install, "PORTABLE", tmp), patch("shutil.which", return_value=None):
            found = install.discover(data)
            self.assertIsNone(found.dotnet)
            self.assertEqual(found.pack, pack)
            self.assertEqual(found.build(), tmp / "SpirePilot.dll")
            (tmp / "SpirePilot.dll").write_bytes(b"other")
            with self.assertRaisesRegex(FileNotFoundError, "便携"):
                install.discover(data, mode="game")

    def test_framework_filter_excludes_game_and_unrelated_files(self):
        folder, _ = self.game(self.root, "data_sts2_windows_x86_64")
        for n in ("System.Runtime.dll", "mscorlib.dll", "SomeMod.dll", "._System.Foo.dll"):
            (folder / n).touch()
        self.assertEqual({p.name for p in runtime.framework(folder)}, {"System.Runtime.dll", "mscorlib.dll"})
