"""Check packer hactool discovery without game files."""

import sys
import hashlib
import io
import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import pack_nup
import nup
import nup_writer
import make_fake_game
import test_extract_fonts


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


class PackNupTests(unittest.TestCase):
    def test_writer_round_trips_base_update_and_dlc(self):
        for compress in (False, True):
            with self.subTest(compress=compress), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                base, update, dlc = (root / name for name in ('base', 'update', 'dlc'))
                for directory in (base, update):
                    (directory / 'exefs').mkdir(parents=True)
                    (directory / 'romfs').mkdir()
                    (directory / 'exefs' / 'main').write_bytes(b'NSO0' + b'A' * 1000)
                    (directory / 'exefs' / 'main.npdm').write_bytes(b'npdm')
                (base / 'romfs' / 'asset').write_bytes(b'old')
                (update / 'romfs' / 'asset').write_bytes(b'new' * 500)
                (dlc / 'romfs').mkdir(parents=True)
                (dlc / 'romfs' / 'empty').write_bytes(b'')
                output = root / 'game.nup'
                app = 0x01008F6008C5E000
                nup_writer.write_package(output, [(app, 0, 0, base), (app, 786432, 1, update),
                                                   (app + 0x1001, 0, 2, dlc)], compress)
                with output.open('rb') as source:
                    header = source.read(0x80)
                    toc_size = struct.unpack_from('<Q', header, 0x10)[0]
                    self.assertEqual(header[0x18:0x38], hashlib.sha256(source.read(toc_size)).digest())
                    self.assertEqual(struct.unpack_from('<Q', header, 0x40)[0], output.stat().st_size)
                with nup.Package(output) as package:
                    game = package.game_title()
                    self.assertEqual(game['version'], 786432)
                    package.extract_tree(game['romfs'], root / 'unpacked')
                    self.assertEqual((root / 'unpacked' / 'asset').read_bytes(), b'new' * 500)
                    self.assertEqual([i for i, _ in package.dlc_titles(app)], [1])
                    title = package.dlc_titles(app)[0][1]
                    package.extract_tree(title['romfs'], root / 'dlc-unpacked')
                    self.assertEqual((root / 'dlc-unpacked' / 'empty').read_bytes(), b'')

    def test_failed_write_preserves_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            output = root / 'existing.nup'
            output.write_bytes(b'original')
            with self.assertRaisesRegex(ValueError, 'No ExeFS or RomFS'):
                nup_writer.write_package(output, [(1, 0, 0, source)])
            self.assertEqual(output.read_bytes(), b'original')
            (source / 'romfs').mkdir()
            (source / 'romfs' / 'file').write_bytes(b'content')
            with mock.patch.object(nup_writer.zstd, 'ZstdCompressor', side_effect=RuntimeError('test error')):
                with self.assertRaisesRegex(RuntimeError, 'test error'):
                    nup_writer.write_package(output, [(1, 0, 0, source)], True)
            self.assertEqual(output.read_bytes(), b'original')
            self.assertEqual(list(root.glob('.nup-*.tmp')), [])

    def test_incompressible_content_is_stored_raw(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            (source / 'romfs').mkdir(parents=True)
            data = bytes(range(96))
            (source / 'romfs' / 'data').write_bytes(data)
            output = root / 'output.nup'
            nup_writer.write_package(output, [(1, 0, 0, source)], True)
            with nup.Package(output) as package:
                self.assertEqual(package._file(0)[-1], 0)
                self.assertEqual(b''.join(package._file_chunks(0)), data)

    def test_reads_cnmt_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nca = SimpleNamespace(content_type=1, offset=0, size=1)
            app = 0x01008F6008C5E800

            def fake_hactool(executable, args, title_keys):
                directory = Path(next(a.split('=', 1)[1] for a in args if str(a).startswith('--section0dir=')))
                (directory / 'meta.cnmt').write_bytes(struct.pack('<QIB19x', app, 786432, 0x81))

            with mock.patch.object(pack_nup, 'copy_range'), mock.patch.object(pack_nup, 'run_hactool', fake_hactool):
                # The copied NCA is removed after metadata extraction.
                with mock.patch.object(Path, 'unlink'):
                    result = pack_nup.metadata_versions(root / 'update.nsp', [nca], root / 'hactool',
                                                        root / 'keys', root / 'tickets', root)
            self.assertEqual(result, {app: 786432})

    def test_rejects_mismatched_dlc_id_count(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, update, dlc, keys = (root / name for name in ('base', 'update', 'dlc', 'keys'))
            for path in (base, update, dlc, keys):
                path.touch()
            with self.assertRaisesRegex(pack_nup.GameFileError, '--dlc and --dlc-id'):
                pack_nup.pack_to_nup(root / 'out.nup', base, update, [dlc], keys, False, [])
            self.assertFalse((root / 'out.nup').exists())

    def test_packs_selected_inputs_and_multiple_dlc_titles(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, update, dlc, keys = (root / name for name in ('base.xci', 'update.nsp', 'dlc.nsp', 'prod.keys'))
            for path in (base, update, dlc, keys):
                path.touch()
            app = 0x01008F6008C5E000
            base_program = SimpleNamespace(title_id=app, offset=0, size=1, content_type=0)
            update_program = SimpleNamespace(title_id=app, content_type=0)
            update_meta = SimpleNamespace(title_id=app | 0x800, content_type=1)
            addons = [SimpleNamespace(title_id=app + 0x1000 + i, content_type=5, offset=0, size=1) for i in (1, 2)]

            def container(path, loaded_keys):
                return ('nsp', {}, {base: [base_program], update: [update_program, update_meta], dlc: addons}[path])

            def program(report, label, path, loaded_keys, directory, *, update):
                exefs = directory / 'exefs'
                exefs.mkdir()
                (exefs / 'main').write_bytes(b'main')
                (exefs / 'main.npdm').write_bytes(b'npdm')
                return (update_program if update else base_program), {}

            def metadata(path, ncas, hactool, keys_file, title_keys, work):
                return {base: {app: 0}, update: {app | 0x800: 786432},
                        dlc: {n.title_id: 0 for n in addons}}[path]

            def run(hactool, args, title_keys=None):
                for arg in args:
                    if str(arg).startswith('--romfsdir='):
                        directory = Path(str(arg).split('=', 1)[1])
                        (directory / 'asset').write_bytes(b'content')

            def fake_merge(base_path, update_path, key_path, loaded_keys, directory, *, hactool):
                directory.mkdir()
                (directory / 'romfs.bin').touch()

            output = root / 'output.nup'
            with mock.patch.object(pack_nup, 'ROOT', root), \
                 mock.patch.object(pack_nup, 'find_hactool', return_value=root / 'hactool'), \
                 mock.patch.object(pack_nup, 'load_keys', return_value={}), \
                 mock.patch.object(pack_nup, 'write_hactool_keys'), \
                 mock.patch.object(pack_nup, 'open_container', side_effect=container), \
                 mock.patch.object(pack_nup, 'extract_program', side_effect=program), \
                 mock.patch.object(pack_nup, 'metadata_versions', side_effect=metadata), \
                 mock.patch.object(pack_nup, 'copy_range', side_effect=lambda *a: a[3].touch()), \
                 mock.patch.object(pack_nup, 'run_hactool', side_effect=run), \
                 mock.patch.object(pack_nup, 'merge', side_effect=fake_merge), \
                 mock.patch('sys.stdout', new_callable=io.StringIO) as log:
                pack_nup.pack_to_nup(output, base, update, [dlc], keys, True)
            text = log.getvalue()
            self.assertLess(text.index('Merging the update RomFS...'), text.index('Extracting the merged update RomFS...'))
            self.assertLess(text.index('NUP created:'), text.index('Cleaning up temporary files...'))
            with nup.Package(output) as package:
                self.assertEqual(package.game_title()['version'], 786432)
                self.assertEqual([index for index, _ in package.dlc_titles(app)], [1, 2])
            self.assertEqual(list((root / 'game').iterdir()), [])

    def test_hactool_extracts_synthetic_containers(self):
        executable = ROOT / 'toolchain' / 'hactool' / ('hactool.exe' if os.name == 'nt' else 'hactool')
        if not executable.is_file():
            self.skipTest('bundled hactool is unavailable')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = make_fake_game.APP
            keys = {'header_key': os.urandom(32), 'key_area_key_application_11': os.urandom(16)}
            keys_path = root / 'prod.keys'
            keys_path.write_text(''.join(f'{name} = {value.hex()}\n' for name, value in keys.items()))

            def meta(title, version, kind):
                cnmt = struct.pack('<QIB19x', title, version, kind)
                return make_fake_game.nca(keys, 1, title, [
                    (b'\x01\x02', 3, make_fake_game.pfs0([('synthetic.cnmt', cnmt)]))])

            image = test_extract_fonts.romfs({'synthetic.dat': b'content'})
            program = test_extract_fonts.font_nca(keys, f'{app:016X}', image, content_type=0)
            addon = test_extract_fonts.font_nca(keys, f'{app + 0x1001:016X}', image, content_type=5)
            base, update, dlc = (root / name for name in ('base.nsp', 'update.nsp', 'dlc.nsp'))
            base.write_bytes(make_fake_game.pfs0([('base.nca', program), ('base.cnmt.nca', meta(app, 0, 0x80))]))
            update.write_bytes(make_fake_game.pfs0([('update.nca', program),
                                                     ('update.cnmt.nca', meta(app | 0x800, 786432, 0x81))]))
            dlc.write_bytes(make_fake_game.pfs0([('dlc.nca', addon),
                                                  ('dlc.cnmt.nca', meta(app + 0x1001, 0, 0x82))]))

            def program_extraction(report, label, path, loaded_keys, directory, *, update):
                exefs = directory / 'exefs'
                exefs.mkdir()
                (exefs / 'main').write_bytes(b'main')
                (exefs / 'main.npdm').write_bytes(b'npdm')
                return pack_nup.open_container(path, loaded_keys)[2][0], {}

            def fake_merge(base_path, update_path, key_path, loaded_keys, directory, *, hactool):
                directory.mkdir()
                (directory / 'romfs.bin').write_bytes(image)

            output = root / 'output.nup'
            with mock.patch.object(pack_nup, 'ROOT', root), \
                 mock.patch.object(pack_nup, 'extract_program', side_effect=program_extraction), \
                 mock.patch.object(pack_nup, 'merge', side_effect=fake_merge):
                pack_nup.pack_to_nup(output, base, update, [dlc], keys_path, True)
            with nup.Package(output) as package:
                game = package.game_title()
                package.extract_tree(game['romfs'], root / 'out')
                self.assertEqual((root / 'out' / 'synthetic.dat').read_bytes(), b'content')
                self.assertEqual([i for i, _ in package.dlc_titles(app)], [1])


if __name__ == '__main__':
    unittest.main()
