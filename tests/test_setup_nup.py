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
            # Without firmware a NUP sets up with the free fallback fonts, and the fonts step is left out.
            args.firmware = None
            setup_build.check(args)
            config = (project / 'config.local.toml').read_text(encoding='utf-8')
            assert 'update = ""' in config
            assert str(nup_path) in config and str(firmware) not in config
            assert not setup_build.fonts_source(args)
            assert 'fonts' not in setup_build.plan({'done': []}, setup_build.fonts_source(args))

            # A NUP is unencrypted: alone it sets up without prod.keys, and the config names none.
            args.keys = None
            setup_build.check(args)
            config = (project / 'config.local.toml').read_text(encoding='utf-8')
            assert 'prod = ""' in config and str(keys) not in config, config
            import extract
            assert extract.load_config(project / 'config.local.toml')[3] is None
            # With a firmware or a DLC (both encrypted) it still needs them.
            args.firmware = firmware
            try:
                setup_build.check(args)
            except setup_build.InputError as error:
                assert error.input == 'firmware' and str(error) == setup_build.FIRMWARE_NEEDS_KEYS, str(error)
            else:
                raise AssertionError('a NUP with a firmware and no prod.keys was accepted')
            args.firmware = None
            dlc = temporary / 'dlc.nsp'
            dlc.write_bytes(b'PFS0')
            args.dlc = [dlc]
            try:
                setup_build.check(args)
            except setup_build.StepError as error:
                assert 'prod.keys are needed' in str(error), str(error)
            else:
                raise AssertionError('a NUP with a DLC and no prod.keys was accepted')
            # A config with DLC but no keys is refused by the extract tools too.
            (project / 'config.local.toml').write_text(
                config.replace('dlc = []', 'dlc = ["' + dlc.as_posix() + '"]'), encoding='utf-8')
            try:
                extract.load_config(project / 'config.local.toml')
            except extract.GameFileError as error:
                assert '[keys] prod is missing' in str(error)
            else:
                raise AssertionError('load_config accepted a DLC without prod.keys')
            args.dlc, args.keys = [], keys

            # A firmware folder without the system font titles is refused, naming the firmware input.
            args.firmware = firmware
            try:
                setup_build.check(args)
            except setup_build.InputError as error:
                assert error.input == 'firmware' and 'has no system font files' in str(error), str(error)
            else:
                raise AssertionError('a firmware folder without font files was accepted')
            assert setup_build.fonts_source(args)
            assert 'fonts' in setup_build.plan({'done': []}, setup_build.fonts_source(args))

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
            assert setup_build.fonts_source(args), 'an XCI carries the system fonts'

            # An XCI is encrypted: without prod.keys it is refused.
            args.update, args.keys = update, None
            try:
                setup_build.check(args)
            except setup_build.StepError as error:
                assert 'prod.keys are needed' in str(error), str(error)
            else:
                raise AssertionError('an XCI without prod.keys was accepted')
            args.keys = keys

            # A base game as NSP without firmware sets up too (free fallback fonts).
            nsp = temporary / 'game.nsp'
            nsp.write_bytes(b'PFS0')
            args.base, args.update, args.firmware = nsp, update, None
            setup_build.check(args)
            assert not setup_build.fonts_source(args)

    print('test_setup_nup: OK')


if __name__ == '__main__':
    main()
