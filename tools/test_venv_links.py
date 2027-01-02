"""Regression checks for links created by a POSIX --copies virtual environment."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SETUP = Path(__file__).resolve().parents[1] / "setup.py"
spec = importlib.util.spec_from_file_location("design_dispatch_setup", SETUP)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class VirtualEnvironmentLinks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dd 交接 links-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "venv"
        self.lib = self.root / "lib"
        self.lib.mkdir(parents=True)
        (self.lib / "module.py").write_text("value = 1\n", encoding="utf8")

    def link(self, path, target, directory=True):
        try:
            os.symlink(target, path, target_is_directory=directory)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symlink creation unavailable: {error}")

    def test_regular_environment_hashes_files(self):
        self.assertEqual(setup.files(self.root, allow_venv_lib64=True), {"lib/module.py": setup.sha(self.lib / "module.py")})

    def test_redirected_environment_root_is_rejected(self):
        original = Path.is_symlink
        with patch.object(Path, "is_symlink", lambda path: path == self.root or original(path)):
            with self.assertRaises(SystemExit):
                setup.files(self.root, allow_venv_lib64=True)

    def test_standard_link_policy_without_symlink_privileges(self):
        alias = self.root / "lib64"
        with patch.object(setup.os, "readlink", return_value="lib"):
            self.assertTrue(setup.standard_venv_link(self.root, alias, "posix"))
            self.assertFalse(setup.standard_venv_link(self.root, alias, "nt"))
            self.assertFalse(setup.standard_venv_link(self.root, self.root / "bin", "posix"))
        for target in ("../lib", "./lib", str(self.lib), "missing"):
            with self.subTest(target=target), patch.object(setup.os, "readlink", return_value=target):
                self.assertFalse(setup.standard_venv_link(self.root, alias, "posix"))

    @unittest.skipIf(os.name == "nt", "POSIX virtual environments only")
    def test_cpython_lib64_alias_is_accepted_without_duplicate_hashes(self):
        self.link(self.root / "lib64", "lib")
        self.assertEqual(setup.files(self.root, allow_venv_lib64=True), {"lib/module.py": setup.sha(self.lib / "module.py")})
        with self.assertRaises(SystemExit):
            setup.files(self.root)

    def test_external_and_dangling_aliases_are_rejected(self):
        for target in (self.temp.name, "missing"):
            with self.subTest(target=target):
                alias = self.root / "lib64"
                self.link(alias, target)
                with self.assertRaises(SystemExit):
                    setup.files(self.root, allow_venv_lib64=True)
                alias.unlink()

    def test_other_links_are_rejected_even_with_internal_targets(self):
        for alias_name in ("lib32", "bin"):
            with self.subTest(alias_name=alias_name):
                alias = self.root / alias_name
                self.link(alias, "lib")
                with self.assertRaises(SystemExit):
                    setup.files(self.root, allow_venv_lib64=True)
                alias.unlink()

    def test_lib64_must_point_directly_to_lib(self):
        (self.root / "alias").mkdir()
        for target in ("alias", "./lib"):
            with self.subTest(target=target):
                alias = self.root / "lib64"
                self.link(alias, target)
                with self.assertRaises(SystemExit):
                    setup.files(self.root, allow_venv_lib64=True)
                alias.unlink()


if __name__ == "__main__":
    unittest.main()
