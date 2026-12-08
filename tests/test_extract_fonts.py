"""Check tools/extract_fonts.py on a made-up firmware, as a folder and as a .zip. No firmware, fonts or keys needed.

Builds the five shared-font system data NCAs (titles 0100000000000810-814) in the real layout: an encrypted NCA3 header,
an AES-CTR RomFS section with all six IVFC hash levels, and BFTTF files inside. Every key is random and every "font" is a
few made-up bytes. Then checks that the fonts come out the same from the folder and from the .zip (read in place), that
a firmware without the font titles, with some missing or unreadable with the keys is refused with a reason for the
player as the last line, and that an NSP base game without firmware extracts nothing (the runtime's free fallback).

  python tests/test_extract_fonts.py
"""

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path(__file__).resolve().parent.parent
NONE = 0xFFFFFFFF
KEYGEN = 0x12
BFTTF_MAGIC = 0x7f9a0218
FONT_FILES = {   # title -> BFTTF files in its RomFS (the names MacNativeGames' extract_shared_fonts.py looks for)
    '0100000000000810': ['nintendo_ext_003.bfttf'],
    '0100000000000811': ['nintendo_udsg-r_std_003.bfttf'],
    '0100000000000812': ['nintendo_udsg-r_ko_003.bfttf'],
    '0100000000000813': ['nintendo_udjxh-db_zh-tw_003.bfttf'],
    '0100000000000814': ['nintendo_udsg-r_org_zh-cn_003.bfttf', 'nintendo_udsg-r_ext_zh-cn_003.bfttf'],
}
NO_FONTS = 'has no system font files (titles 0100000000000810-814)'


def enc(key, mode, data):
    c = Cipher(algorithms.AES(key), mode).encryptor()
    return c.update(data) + c.finalize()


def bfttf(seed):
    """A BFTTF file around made-up bytes that start like a TrueType font: words XORed with a key, big-endian."""
    payload = b'\x00\x01\x00\x00' + hashlib.sha256(seed.encode()).digest() * 4
    key = struct.unpack('>I', os.urandom(4))[0]
    words = struct.unpack(f'>{len(payload) // 4}I', payload)
    return struct.pack('>II', BFTTF_MAGIC ^ key, len(payload) ^ key) + struct.pack(f'>{len(words)}I', *(w ^ key for w in words))


def romfs(files):
    """A RomFS image with the files in its root folder (the layout tools/vendor/macnativegames/extract_romfs.py reads)."""
    meta, data, offsets = b'', b'', []
    names = list(files)
    for name in names:
        raw = name.encode()
        offsets.append(len(meta))
        meta += b'\0' * (32 + len(raw) + (-len(raw) % 4))
        data += b'\0' * (-len(data) % 16)
        files[name] = (len(data), files[name])
        data += files[name][1]
    entries = bytearray(meta)
    for i, name in enumerate(names):
        raw = name.encode()
        nxt = offsets[i + 1] if i + 1 < len(names) else NONE
        struct.pack_into('<IIQQII', entries, offsets[i], 0, nxt, files[name][0], len(files[name][1]), NONE, len(raw))
        entries[offsets[i] + 32:offsets[i] + 32 + len(raw)] = raw
    dirs = struct.pack('<6I', 0, NONE, NONE, 0, NONE, 0)
    dir_off, file_off = 80, 80 + len(dirs)
    data_off = (file_off + len(entries) + 15) & ~15
    head = struct.pack('<10Q', 80, dir_off, 0, dir_off, len(dirs), file_off, 0, file_off, len(entries), data_off)
    image = head + dirs + bytes(entries)
    return image + bytes(data_off - len(image)) + data


def font_nca(keys, title, image, content_type=4):
    """A data NCA whose one section is the RomFS image under a six-level IVFC hash tree, AES-CTR encrypted."""
    power = 12
    block = 1 << power
    levels = [image]
    for _ in range(5):   # level 4 hashes the blocks of level 5, and so on up to level 0
        prev = levels[0]
        levels.insert(0, b''.join(hashlib.sha256(prev[i:i + block].ljust(block, b'\0')).digest()
                                  for i in range(0, len(prev), block)))
    fs = bytearray(0x200)
    fs[0:2] = b'\x02\x00'
    fs[2:5] = bytes([0, 3, 3])        # RomFS, IVFC hashes, AES-CTR
    fs[8:12] = b'IVFC'
    struct.pack_into('<III', fs, 12, 0x20000, 32, 7)
    body, rel = b'', 0
    for j, level in enumerate(levels):
        struct.pack_into('<QQII', fs, 0x18 + j * 24, rel, len(level), power, 0)
        padded = level + b'\0' * (-len(level) % 0x200)
        body += padded
        rel += len(padded)
    fs[0xc8:0xe8] = hashlib.sha256(levels[0].ljust(block, b'\0')).digest()
    fs[0x140:0x148] = os.urandom(8)
    ctr_key = os.urandom(16)
    start = 0xC00
    plain = body
    iv = bytes(fs[0x140:0x148])[::-1] + (start // 16).to_bytes(8, 'big')
    section = enc(ctr_key, modes.CTR(iv), plain)
    hdr = bytearray(0xC00)
    hdr[0x200:0x204] = b'NCA3'
    hdr[0x205] = content_type
    hdr[0x206] = 2
    struct.pack_into('<Q', hdr, 0x208, start + len(section))
    struct.pack_into('<Q', hdr, 0x210, int(title, 16))
    hdr[0x220] = KEYGEN
    struct.pack_into('<II', hdr, 0x240, start // 0x200, (start + len(section)) // 0x200)
    hdr[0x280:0x2A0] = hashlib.sha256(fs).digest()
    hdr[0x400:0x600] = fs
    gen = f'{KEYGEN - 1:02x}'
    hdr[0x300:0x340] = enc(keys[f'key_area_key_application_{gen}'], modes.ECB(), bytes(32) + ctr_key + bytes(16))
    raw = b''.join(enc(keys['header_key'], modes.XTS(i.to_bytes(16, 'big')), bytes(hdr[i * 512:(i + 1) * 512]))
                   for i in range(6))
    return raw + section


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / 'tools' / 'extract_fonts.py'), *map(str, args)],
                          capture_output=True, text=True)


def last_line(r):
    return (r.stderr.strip() or r.stdout.strip()).splitlines()[-1]


def main():
    gen = f'{KEYGEN - 1:02x}'
    keys = {'header_key': os.urandom(32), f'key_area_key_application_{gen}': os.urandom(16)}
    with tempfile.TemporaryDirectory() as temporary:
        tmp = Path(temporary)
        (tmp / 'prod.keys').write_text(''.join(f'{k} = {v.hex()}\n' for k, v in keys.items()))
        other = {'header_key': os.urandom(32), f'key_area_key_application_{gen}': os.urandom(16)}
        (tmp / 'other.keys').write_text(''.join(f'{k} = {v.hex()}\n' for k, v in other.items()))
        (tmp / 'game.nsp').write_bytes(b'PFS0')
        for name, keyfile in (('config.toml', 'prod.keys'), ('other.toml', 'other.keys')):
            (tmp / name).write_text(f"[game]\nbase = '{(tmp / 'game.nsp').as_posix()}'\n"
                                    f"[keys]\nprod = '{(tmp / keyfile).as_posix()}'\n")
        config = tmp / 'config.toml'

        fonts, ncas = {}, {}
        for title, names in FONT_FILES.items():
            files = {n: bfttf(n) for n in names}
            fonts.update(files)
            ncas[title] = font_nca(keys, title, romfs(dict(files)))
        unrelated = font_nca(keys, '0100000000000823', romfs({'readme.txt': b'not a font'}))

        folder = tmp / 'firmware'
        folder.mkdir()
        for i, (title, data) in enumerate(ncas.items()):
            if i == 0:   # one as an installed <id>.nca/00 folder, as in a console's registered folder
                (folder / f'{i:032x}.nca').mkdir()
                (folder / f'{i:032x}.nca' / '00').write_bytes(data)
            else:
                (folder / f'{i:032x}.nca').write_bytes(data)
        (folder / 'ffff.nca').write_bytes(unrelated)
        archive = tmp / 'firmware.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for i, data in enumerate(ncas.values()):
                z.writestr(f'Firmware 99.0.0/{i:032x}.nca', data)
            z.writestr('Firmware 99.0.0/ffff.nca', unrelated)
            z.writestr('Firmware 99.0.0/readme.txt', 'made up')

        expected = {0: 'nintendo_udsg-r_std_003.bfttf', 1: 'nintendo_udsg-r_org_zh-cn_003.bfttf',
                    2: 'nintendo_udsg-r_ext_zh-cn_003.bfttf', 3: 'nintendo_udjxh-db_zh-tw_003.bfttf',
                    4: 'nintendo_udsg-r_ko_003.bfttf', 5: 'nintendo_ext_003.bfttf'}
        for source in (folder, archive):
            out = tmp / f'out-{source.name}'
            r = run('--config', config, '--firmware', source, '--out', out)
            assert r.returncode == 0, r.stdout + r.stderr
            written = sorted(p.name for p in out.glob('*.bfttf'))
            assert len(written) == 6, written
            for kind, name in expected.items():
                got = next(out.glob(f'{kind}-*.bfttf')).read_bytes()
                assert got == fonts[name], f'{source.name}: font {kind} differs'
            manifest = json.loads((out / 'manifest.json').read_text())
            assert manifest['status'] == 'pass' and len(manifest['fonts']) == 6
            report = r.stdout + r.stderr
            assert not any(v.hex() in report for v in keys.values()), 'a key value leaked into the report'
            print(f'{source.name}: six fonts extracted and checked')
            r = run('--config', config, '--firmware', source, '--check')
            assert r.returncode == 0 and 'all 5 system font titles found' in r.stdout, r.stdout + r.stderr

        # A firmware without the font titles: refused with the reason as the last line.
        empty = tmp / 'not-firmware'
        empty.mkdir()
        (empty / 'ffff.nca').write_bytes(unrelated)
        (empty / 'notes.txt').write_text('made up')
        r = run('--config', config, '--firmware', empty, '--out', tmp / 'out-empty')
        assert r.returncode != 0 and last_line(r) == f'error: That folder {NO_FONTS}', r.stdout + r.stderr
        assert not (tmp / 'out-empty').exists()
        nothing = tmp / 'nothing'
        nothing.mkdir()
        r = run('--config', config, '--firmware', nothing, '--check')
        assert r.returncode != 0 and last_line(r) == f'error: That folder {NO_FONTS}', r.stdout + r.stderr
        bad_zip = tmp / 'photos.zip'
        with zipfile.ZipFile(bad_zip, 'w') as z:
            z.writestr('a.nca', unrelated)
            z.writestr('b.jpg', b'made up')
        r = run('--config', config, '--firmware', bad_zip, '--check')
        assert r.returncode != 0 and last_line(r) == f'error: That .zip {NO_FONTS}', r.stdout + r.stderr
        not_zip = tmp / 'firmware-not-really.zip'
        not_zip.write_bytes(b'not a zip')
        r = run('--config', config, '--firmware', not_zip, '--check')
        assert r.returncode != 0 and 'a folder of NCA files or a .zip of one' in last_line(r), r.stdout + r.stderr
        partial = tmp / 'partial'
        partial.mkdir()
        for i, (title, data) in enumerate(ncas.items()):
            if title != '0100000000000812':
                (partial / f'{i:032x}.nca').write_bytes(data)
        r = run('--config', config, '--firmware', partial, '--check')
        assert r.returncode != 0 and last_line(r) == ('error: That folder is missing system font files (titles '
                                                      '0100000000000812)'), r.stdout + r.stderr
        r = run('--config', tmp / 'other.toml', '--firmware', folder, '--check')
        assert r.returncode != 0 and 'none could be read with your prod.keys' in last_line(r), r.stdout + r.stderr
        r = run('--config', config, '--firmware', tmp / 'missing', '--check')
        assert r.returncode != 0 and 'was not found' in last_line(r), r.stdout + r.stderr
        print('refused: no font titles (folder, empty folder, .zip), not a zip, a missing title, other keys, missing')

        # An NSP base game without firmware: nothing to extract, the runtime uses its free fallback fonts.
        r = run('--config', config, '--out', tmp / 'out-none')
        assert r.returncode == 0 and 'free fallback fonts' in r.stdout, r.stdout + r.stderr
        assert not (tmp / 'out-none').exists()
        print('NSP base game without firmware: no fonts extracted, fallback announced')
    print('test_extract_fonts: OK')


if __name__ == '__main__':
    main()
