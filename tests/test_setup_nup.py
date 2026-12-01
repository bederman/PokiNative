"""Check NUP setup requirements and the optional update config without game files."""

import argparse
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import setup_build
from test_nup import build_package


def main():
    app_id = 0x01008F6008C5E000
    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)
        project = temporary / 'project'
        project.mkdir()
        nup_path = temporary / 'game.nup'
        build_package(nup_path, [
            (app_id, 4, {'main': b'NSO0' + bytes(0x80), 'main.npdm': b'npdm'}, {'Worlds': {'world.bin': b'x'}}),
        ])
        keys = temporary / 'prod.keys'
        keys.write_text('header_key=' + '0' * 32 + '\n', encoding='utf-8')
        firmware = temporary / 'firmware'
        firmware.mkdir()
        hactool = temporary / 'hactool'
        xlate = temporary / 'xlate'
        hactool.write_text('', encoding='utf-8')
        xlate.write_text('', encoding='utf-8')
        free = type('DiskUsage', (), {'free': 40 << 30})()
        args = argparse.Namespace(base=nup_path, update=None, dlc=[], keys=keys, firmware=firmware)

        with mock.patch.object(setup_build, 'ROOT', project), \
             mock.patch.object(setup_build, 'HACTOOL', hactool), \
             mock.patch.object(setup_build, 'XLATE', xlate), \
             mock.patch.object(setup_build, 'FREE_GB', 0), \
             mock.patch.object(setup_build.shutil, 'disk_usage', return_value=free):
            setup_build.check(args)
            config = (project / 'config.local.toml').read_text(encoding='utf-8')
            assert 'update = ""' in config
            assert str(nup_path) in config and str(firmware) not in config

            args.firmware = None
            try:
                setup_build.check(args)
            except setup_build.StepError as error:
                assert 'shared system fonts' in str(error)
            else:
                raise AssertionError('NUP without firmware was accepted')

            args.firmware = firmware
            args.update = temporary / 'update.nsp'
            try:
                setup_build.check(args)
            except setup_build.StepError as error:
                assert 'already supplies the game update' in str(error)
            else:
                raise AssertionError('NUP plus a separate update was accepted')

            xci = temporary / 'game.xci'
            xci.write_bytes(bytes(0x100) + b'HEAD')
            update = temporary / 'update.nsp'
            update.write_bytes(b'PFS0')
            args.base = xci
            args.update = update
            args.firmware = None
            setup_build.check(args)
            config = (project / 'config.local.toml').read_text(encoding='utf-8')
            assert str(update) in config and 'update = ""' not in config

            args.update = None
            try:
                setup_build.check(args)
            except setup_build.StepError as error:
                assert 'needs its separate update' in str(error)
            else:
                raise AssertionError('XCI without an update was accepted')

    print('test_setup_nup: OK')


if __name__ == '__main__':
    main()
