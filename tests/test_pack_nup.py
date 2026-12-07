"""Check packer hactool discovery without game files."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import pack_nup


class FindHactoolTests(unittest.TestCase):
    def test_prefers_bundled_hactool(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = 'hactool.exe' if pack_nup.os.name == 'nt' else 'hactool'
            bundled = root / 'toolchain' / 'hactool' / executable
            bundled.parent.mkdir(parents=True)
            bundled.touch()
            with mock.patch.object(pack_nup, '__file__', str(root / 'tools' / 'pack_nup.py')), \
                 mock.patch.object(pack_nup.shutil, 'which', return_value='other-hactool'):
                self.assertEqual(pack_nup.find_hactool(), bundled)

    def test_falls_back_to_bin_and_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = 'hactool.exe' if pack_nup.os.name == 'nt' else 'hactool'
            legacy = root / 'bin' / executable
            legacy.parent.mkdir()
            legacy.touch()
            with mock.patch.object(pack_nup, '__file__', str(root / 'tools' / 'pack_nup.py')), \
                 mock.patch.object(pack_nup.shutil, 'which', return_value='other-hactool'):
                self.assertEqual(pack_nup.find_hactool(), legacy)
                legacy.unlink()
                self.assertEqual(pack_nup.find_hactool(), Path('other-hactool'))

    def test_missing_hactool_reports_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.object(pack_nup, '__file__', str(root / 'tools' / 'pack_nup.py')), \
                 mock.patch.object(pack_nup.shutil, 'which', return_value=None):
                with self.assertRaisesRegex(pack_nup.PackerError, 'hactool not found'):
                    pack_nup.find_hactool()


if __name__ == '__main__':
    unittest.main()
