"""Extract the Switch system shared fonts (nn::pl) into game/firmware/shared-fonts.

The game asks nn::pl for all six shared fonts at start (Standard, Chinese Simplified and its extension, Chinese
Traditional, Korean, Nintendo extension). They are not in the game's files but in system data NCAs
0100000000000810..814. A game card carries the system update it needs, so the base game XCI named in
config.local.toml holds them in its update partition; the console's firmware works too (--firmware), as a folder of
NCA files or as a .zip of one (read in place, nothing unpacked).

A base game as NSP or NUP with no firmware has no source for them: then nothing is extracted, and runtime/ov_system.c
uses the free fallback fonts of runtime/fonts (Noto Sans CJK JP, SC, TC and KR, SIL Open Font License; no Nintendo
button icons). A firmware without the font titles is refused with a reason for the player as the last line.

The work is done by MacNativeGames' extract_shared_fonts.py (tools/vendor/macnativegames, unmodified): it verifies
every NCA FS header, all six IVFC levels and each BFTTF header. The keys file is read by that script; key values are
never printed. The report lists font types and sizes only. runtime/ov_system.c reads the fonts from
<romfs>/../firmware/shared-fonts, i.e. game/firmware/shared-fonts.

  .venv\\Scripts\\python tools\\extract_fonts.py [--firmware <NCA folder or .zip>]
"""

import argparse
import json
import struct
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / 'tools' / 'vendor' / 'macnativegames'
OUT = ROOT / 'game' / 'firmware' / 'shared-fonts'
# The vendored scripts import each other by bare module name.
sys.path.insert(0, str(VENDOR))
import extract_shared_fonts  # noqa: E402
from extract_exefs import load_keys  # noqa: E402

FONT_TITLES = sorted({title for _, _, title, _ in extract_shared_fonts.FONTS})


class FirmwareError(Exception):
    """The firmware the player chose cannot give the shared fonts; the text is the reason for the player.
    tools/setup_build.py passes it on as "INPUT firmware <reason>", and the launchers print it in RecompLauncher's
    "wrong-input firmware <reason>" line (their WrongInput helper)."""


def _kind(firmware):
    return 'That .zip' if firmware.suffix.lower() == '.zip' else 'That folder'


def _zip_ncas(archive):
    """(name, zipfile.Path) of each NCA in a firmware .zip, at any depth: <id>.nca files and <id>.nca/00 parts."""
    found = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        name = info.filename.rstrip('/')
        parts = name.split('/')
        if parts[-1].lower().endswith('.nca') or (parts[-1] == '00' and len(parts) > 1 and
                                                  parts[-2].lower().endswith('.nca')):
            found.append((name, zipfile.Path(archive, info.filename)))
    return found


def _folder_ncas(folder):
    """(name, Path) of each NCA in a firmware folder, as the vendored script reads it: <id>.nca files or folders."""
    found = []
    for path in sorted(folder.iterdir()):
        if path.is_dir():
            path = path / '00'
        if path.is_file() and (path.name == '00' or path.suffix.lower() == '.nca'):
            found.append((path.name if path.name != '00' else path.parent.name, path))
    return found


def font_ncas(firmware, keys, archive=None):
    """title ID -> openable NCA (a Path, or a zipfile.Path in archive) for each shared-font title of the firmware.
    Reads only the NCA headers. Raises FirmwareError with the reason for the player when a title is missing."""
    if archive is not None:
        ncas = _zip_ncas(archive)
    elif firmware.is_dir():
        ncas = _folder_ncas(firmware)
    else:
        raise FirmwareError(f'The firmware must be a folder of NCA files or a .zip of one: {firmware.name}')
    kind, found, readable = _kind(firmware), {}, 0
    wanted = set(FONT_TITLES)
    for _, nca in ncas:
        with nca.open('rb') as f:
            raw = f.read(0xc00)
        if len(raw) < 0xc00:
            continue
        hdr = extract_shared_fonts.nca_header(_Bytes(raw), keys)
        if hdr[0x200:0x204] != b'NCA3':
            continue
        readable += 1
        title = f'{struct.unpack_from("<Q", hdr, 0x210)[0]:016x}'
        if hdr[0x205] == 4 and title in wanted and title not in found:
            found[title] = nca
    if not found:
        if ncas and not readable:
            raise FirmwareError(f'{kind} has NCA files, but none could be read with your prod.keys: '
                                'use the firmware and prod.keys of the same console')
        raise FirmwareError(f'{kind} has no system font files (titles {FONT_TITLES[0]}-{FONT_TITLES[-1][-3:]})')
    missing = sorted(wanted - found.keys())
    if missing:
        raise FirmwareError(f'{kind} is missing system font files (titles {", ".join(missing)})')
    return found


class _Bytes:
    """The first bytes of an NCA, read like a file (the vendored nca_header seeks and reads)."""
    def __init__(self, data):
        self.data, self.pos = data, 0

    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else len(self.data) + offset if whence == 2 else self.pos + offset
        return self.pos

    def read(self, size=-1):
        out = self.data[self.pos:] if size < 0 else self.data[self.pos:self.pos + size]
        self.pos += len(out)
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--config', type=Path, default=ROOT / 'config.local.toml')
    ap.add_argument('--firmware', type=Path,
                    help="the console's firmware, a folder of NCA files or a .zip of one, instead of the base game XCI")
    ap.add_argument('--check', action='store_true', help='only check that the firmware has the font titles')
    ap.add_argument('--out', type=Path, default=OUT)
    a = ap.parse_args()
    if not a.config.is_file():
        sys.exit(f'error: {a.config.name} not found: copy config.example.toml to config.local.toml and fill in your paths')
    config = tomllib.loads(a.config.read_text(encoding='utf-8'))
    keys = config.get('keys', {}).get('prod')
    base = config.get('game', {}).get('base')
    if not keys:
        sys.exit(f'error: {a.config.name}: [keys] prod is missing')
    if a.firmware:
        try:
            check_firmware(a.firmware, Path(keys))
        except FirmwareError as e:
            print(f'error: {e}', file=sys.stderr, flush=True)
            sys.exit(1)
        if a.check:
            print(f'firmware: all {len(FONT_TITLES)} system font titles found')
            return
    if (a.out / 'manifest.json').is_file():
        print(f'{a.out} already holds verified shared fonts')
        return
    if a.out.exists():
        sys.exit(f'error: {a.out} exists without manifest.json (an interrupted run?): delete the folder and run again')
    if a.firmware:
        source = ['--firmware', str(a.firmware)]
    elif base and Path(base).suffix.lower() == '.xci':
        source = ['--xci', base]
    else:
        print('no firmware given and the base game is not an XCI: no system fonts to extract; the game uses the free '
              'fallback fonts (runtime/fonts: Noto Sans CJK; the Nintendo button icons stay blank)')
        return
    a.out.parent.mkdir(parents=True, exist_ok=True)
    sys.argv = ['extract_shared_fonts.py', '--keys', keys, *source, '--output', str(a.out)]
    print('=' * 72)
    try:
        if a.firmware and a.firmware.suffix.lower() == '.zip':
            # The vendored script reads a folder; for a .zip it gets the NCAs inside it, opened in place.
            with zipfile.ZipFile(a.firmware) as archive:
                titles = font_ncas(a.firmware, load_keys(Path(keys)), archive)
                original = extract_shared_fonts.firmware_data_ncas
                extract_shared_fonts.firmware_data_ncas = lambda folder, k: titles
                try:
                    extract_shared_fonts.main()
                finally:
                    extract_shared_fonts.firmware_data_ncas = original
        else:
            extract_shared_fonts.main()
    except (ValueError, FirmwareError) as e:
        sys.exit(f'error: {e}')
    manifest = json.loads((a.out / 'manifest.json').read_text(encoding='utf-8'))
    for f in manifest['fonts']:
        print(f'font {f["type"]} {f["name"]}: {f["font_bytes"]} bytes, title {f["title_id"]}')
    print(f'written to {a.out}')
    print('=' * 72)


def check_firmware(firmware, keys_path):
    """Raises FirmwareError when the firmware (a folder or a .zip) is missing or lacks a shared-font title."""
    if not firmware.exists():
        raise FirmwareError(f'The firmware folder or .zip was not found: {firmware}')
    keys = load_keys(keys_path)
    if 'header_key' not in keys:
        raise FirmwareError(f'{keys_path.name} has no header_key: is it prod.keys from your console?')
    if firmware.is_file():
        if not zipfile.is_zipfile(firmware):
            raise FirmwareError(f'The firmware must be a folder of NCA files or a .zip of one: {firmware.name}')
        with zipfile.ZipFile(firmware) as archive:
            font_ncas(firmware, keys, archive)
    else:
        font_ncas(firmware, keys)


if __name__ == '__main__':
    main()
