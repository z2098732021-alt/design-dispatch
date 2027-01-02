"""Path checks used when reopening a received scene on Windows."""

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify_scene import checked_subdir, linked_file


class SceneLinks(unittest.TestCase):
    def test_links_with_spaces_and_chinese(self):
        with tempfile.TemporaryDirectory(prefix="dd scene 中文 ") as directory:
            root = Path(directory) / "新 项目"
            release = root / "release"
            checks = root / "architecture" / "checks.json"
            checks.parent.mkdir(parents=True)
            release.mkdir()
            checks.write_text("{}", encoding="utf8")
            outside = Path(directory) / "outside.json"
            outside.write_text("{}", encoding="utf8")
            self.assertEqual(
                linked_file(
                    release,
                    "../architecture/checks.json",
                    root,
                    "missing linked file",
                ),
                checks.resolve(),
            )
            with self.assertRaisesRegex(ValueError, "missing linked file"):
                linked_file(release, "../architecture/missing.json", root, "missing linked file")
            with self.assertRaisesRegex(ValueError, "missing linked file"):
                linked_file(release, "../../outside.json", root, "missing linked file")
            with self.assertRaisesRegex(ValueError, "missing artifact"):
                linked_file(release, "../architecture/checks.json", release, "missing artifact")

    @unittest.skipUnless(sys.platform == "win32", "Windows 8.3 aliases only")
    def test_short_path_alias_resolves_to_same_directory(self):
        with tempfile.TemporaryDirectory(prefix="dd scene alias ") as directory:
            buffer = ctypes.create_unicode_buffer(32768)
            size = ctypes.windll.kernel32.GetShortPathNameW(directory, buffer, len(buffer))
            if not size or size >= len(buffer) or buffer.value.casefold() == directory.casefold():
                self.skipTest("8.3 aliases unavailable on this volume")
            root = Path(buffer.value) / "current"
            release = root / "release"
            checks = root / "architecture" / "checks.json"
            checks.parent.mkdir(parents=True)
            release.mkdir()
            checks.write_text("{}", encoding="utf8")
            self.assertEqual(
                linked_file(release, "../architecture/checks.json", root, "missing linked file"),
                checks.resolve(),
            )
            self.assertNotEqual(root, root.resolve())

    def test_redirected_module_directory_is_outside_project(self):
        with tempfile.TemporaryDirectory(prefix="dd module ") as directory:
            root = Path(directory) / "project"
            outside = Path(directory) / "external"
            root.mkdir()
            outside.mkdir()
            module = root / "architecture"
            try:
                os.symlink(outside, module, target_is_directory=True)
            except OSError as error:
                pwsh = shutil.which("pwsh") if sys.platform == "win32" else None
                if not pwsh:
                    self.skipTest(f"Directory links unavailable: {error}")
                result = subprocess.run(
                    [
                        pwsh,
                        "-NoProfile",
                        "-NonInteractive",
                        "-CommandWithArgs",
                        "param($link, $target) New-Item -ItemType Junction -Path $link -Target $target | Out-Null",
                        str(module),
                        str(outside),
                    ],
                    capture_output=True,
                    text=True,
                )
                if result.returncode:
                    self.skipTest(f"Directory links unavailable: {result.stderr}")
            with self.assertRaisesRegex(ValueError, "outside project architecture"):
                checked_subdir(root, "architecture")


if __name__ == "__main__":
    unittest.main()
