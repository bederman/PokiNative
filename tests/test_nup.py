"""Exercise the NUP reader using synthetic files only."""

import hashlib
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import nup

NONE = 0xFFFFFFFF


def build_package(path, titles):
    directories = []
    files = []
    title_rows = []

    def add_tree(name, tree):
        index = len(directories)
        directories.append({'name': name, 'children': []})
        for child_name, contents in tree.items():
            if isinstance(contents, dict):
                child = add_tree(child_name, contents)
                directories[index]['children'].append(('dir', child))
            else:
                child = len(files)
                files.append((child_name, contents))
                directories[index]['children'].append(('file', child))
        return index

    for title_id, version, exefs_tree, romfs_tree in titles:
        root = add_tree('root', {})
        exefs = add_tree('exefs', exefs_tree) if exefs_tree is not None else NONE
        romfs = add_tree('romfs', romfs_tree) if romfs_tree is not None else NONE
        directories[root]['children'] = [('dir', exefs), ('dir', romfs)]
        if exefs == NONE:
            directories[root]['children'] = [('dir', romfs)]
        title_rows.append((title_id, root, exefs, romfs, version))

    names = bytearray()
    name_refs = {}

    def add_name(name):
        raw = name.encode('utf-8')
        ref = (len(names), len(raw))
        names.extend(raw)
        return ref

    dir_rows = bytearray()
    children = []
    for directory in directories:
        name_ref = add_name(directory['name'])
        first = len(children)
        for kind, child in directory['children']:
            if child == NONE:
                continue
            children.append(child if kind == 'dir' else len(directories) + child)
        dir_rows.extend(struct.pack('<IIIIQ', *name_ref, first, len(children) - first, 0))

    file_rows = bytearray()
    file_data = []
    for name, contents in files:
        if isinstance(contents, tuple):
            data, stored, codec = contents
        else:
            data, stored, codec = contents, contents, 0
        name_ref = add_name(name)
        file_rows.extend(struct.pack('<IIQQQ', *name_ref, len(data), 0, len(stored)))
        file_rows.extend(hashlib.sha256(data).digest())
        file_rows.extend(bytes([codec]) + bytes(15))
        file_data.append(stored)

    title_bytes = bytearray()
    for title_id, root, exefs, romfs, version in title_rows:
        title_bytes.extend(struct.pack('<QIIII', title_id, root, exefs, romfs, version))
        title_bytes.extend(bytes(0x40 - 24))

    child_bytes = struct.pack(f'<{len(children)}I', *children) if children else b''
    strings_offset = 0x30 + len(title_bytes) + len(dir_rows) + len(file_rows) + len(child_bytes)
    metadata_end = 0x80 + strings_offset + len(names)
    data_offset = (metadata_end + 15) & ~15

    position = data_offset
    for index, data in enumerate(file_data):
        struct.pack_into('<Q', file_rows, index * 80 + 16, position)
        position += len(data)

    toc = bytearray(b'TOC\x01')
    toc.extend(struct.pack('<IQQQQ', len(title_rows), len(directories), len(files), strings_offset, len(names)))
    toc.extend(bytes(0x30 - len(toc)))
    header = bytearray(0xB0)
    header[:4] = nup.MAGIC
    header[0x40:0x48] = struct.pack('<Q', position)
    output = header + title_bytes + dir_rows + file_rows + child_bytes + names
    output.extend(bytes(data_offset - len(output)))
    for data in file_data:
        output.extend(data)
    output[0x80:0xB0] = toc
    path.write_bytes(output)


def main():
    app_id = 0x01008F6008C5E000
    dlc_id = app_id + 0x1001
    main_v0 = b'NSO0' + bytes(0x80)
    main_v4 = b'NSO0' + bytes([4]) * 0x80

    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)
        package_path = temporary / 'test.nup'
        build_package(package_path, [
            (app_id, 0, {'main': main_v0, 'main.npdm': b'old'}, {'Worlds': {'old.bin': b'old'}}),
            (app_id, 4, {'main': main_v4, 'main.npdm': b'new'}, {'Worlds': {'world.bin': b'world'}}),
            (dlc_id, 1, None, {'content.bin': b'dlc'}),
        ])
        with nup.Package(package_path) as package:
            game = package.game_title()
            assert game['version'] == 4
            assert game['id'] == app_id
            assert [(index, title['version']) for index, title in package.dlc_titles(app_id)] == [(1, 1)]
            exefs = temporary / 'exefs'
            assert package.extract_tree(game['exefs'], exefs) == (2, len(main_v4) + 3)
            assert (exefs / 'main').read_bytes() == main_v4
            assert (exefs / 'main.npdm').read_bytes() == b'new'
            romfs_dir = temporary / 'dlc' / '1'
            assert package.extract_tree(package.dlc_titles(app_id)[0][1]['romfs'], romfs_dir) == (1, 3)
            assert (romfs_dir / 'content.bin').read_bytes() == b'dlc'

            image = temporary / 'romfs' / 'romfs.bin'
            index = temporary / 'romfs' / 'index.json'
            count, size, _ = package.pack_romfs(game['romfs'], image, index)
            manifest = json.loads(index.read_text(encoding='utf-8'))
            assert (count, size) == (1, 5)
            assert image.read_bytes() == b'world'
            assert manifest['files'] == [{'path': 'Worlds/world.bin', 'offset': 0, 'size': 5}]

        unsafe_path = temporary / 'unsafe.nup'
        build_package(unsafe_path, [
            (app_id, 4, {'main': main_v4, 'main.npdm': b'npdm'}, {'Worlds': {'../outside': b'bad'}}),
        ])
        with nup.Package(unsafe_path) as package:
            try:
                package._tree_files(package.game_title()['romfs'])
            except nup.NupError as error:
                assert 'unsafe' in str(error)
            else:
                raise AssertionError('unsafe NUP path was accepted')

        incomplete = temporary / 'incomplete.nup'
        incomplete.write_bytes(package_path.read_bytes()[:-1])
        try:
            with nup.Package(incomplete):
                pass
        except nup.NupError as error:
            assert 'incomplete' in str(error)
        else:
            raise AssertionError('truncated NUP package was accepted')

        corrupt = temporary / 'corrupt.nup'
        build_package(corrupt, [
            (app_id, 4, {'main': main_v4, 'main.npdm': b'npdm'}, {'Worlds': {'world.bin': b'world'}}),
        ])
        corrupt_bytes = bytearray(corrupt.read_bytes())
        corrupt_bytes[-1] ^= 1
        corrupt.write_bytes(corrupt_bytes)
        with nup.Package(corrupt) as package:
            try:
                package.extract_tree(package.game_title()['romfs'], temporary / 'corrupt-romfs')
            except nup.NupError as error:
                assert 'SHA-256' in str(error)
            else:
                raise AssertionError('a NUP file with an invalid hash was accepted')

        try:
            from compression import zstd
        except ImportError:
            print('test_nup: compressed fixture skipped (compression.zstd unavailable)')
        else:
            compressed = temporary / 'compressed.nup'
            payload = b'compressed RomFS data' * 128
            build_package(compressed, [
                (app_id, 4, {'main': main_v4, 'main.npdm': b'npdm'},
                 {'Worlds': {'world.bin': (payload, zstd.compress(payload), 1)}}),
            ])
            with nup.Package(compressed) as package:
                output = temporary / 'compressed-romfs'
                assert package.extract_tree(package.game_title()['romfs'], output) == (1, len(payload))
                assert (output / 'Worlds' / 'world.bin').read_bytes() == payload

    print('test_nup: OK')


if __name__ == '__main__':
    main()
