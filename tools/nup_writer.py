"""Write standard NUP archives from extracted content trees."""

import hashlib
import os
import struct
import tempfile
from compression import zstd
from pathlib import Path

import nup

CHUNK_SIZE = 4 << 20


def write_package(output, packages, compress=False):
    """Write (title ID, version, kind, directory) packages to an atomically replaced NUP."""
    directories, files, titles = [], [], []

    def tree(path, name, depth=0):
        if depth > 64:
            raise ValueError(f'NUP directory tree is too deep: {path}')
        nup._safe_name(name.encode('utf-8'))
        index = len(directories)
        directories.append((name, []))
        children = directories[index][1]
        seen = set()
        for item in sorted(path.iterdir(), key=lambda p: p.name.encode('utf-8')):
            if item.name == '.listing':
                continue
            nup._safe_name(item.name.encode('utf-8'))
            if item.name.casefold() in seen:
                raise ValueError(f'Conflicting NUP names in {path}: {item.name}')
            seen.add(item.name.casefold())
            if item.is_symlink():
                raise ValueError(f'Cannot pack symbolic link: {item}')
            if item.is_dir():
                children.append(('dir', tree(item, item.name, depth + 1)))
            elif item.is_file():
                children.append(('file', len(files)))
                files.append((item.name, item))
            else:
                raise ValueError(f'Cannot pack non-file: {item}')
        return index

    for title_id, version, kind, path in packages:
        path = Path(path)
        root = tree(path, 'root')
        children = directories[root][1]
        content = {directories[index][0]: index for typ, index in children if typ == 'dir'}
        exefs, romfs = content.get('exefs', nup.NONE), content.get('romfs', nup.NONE)
        if exefs == nup.NONE and romfs == nup.NONE:
            raise ValueError(f'No ExeFS or RomFS directory in {path}')
        npdm = path / 'exefs' / 'main.npdm'
        metadata = b''
        if npdm.is_file():
            data = npdm.read_bytes()
            metadata = struct.pack('<HHI', 1, 0, len(data)) + data
        titles.append((title_id, version, kind, root, exefs, romfs, metadata))

    if not titles or len(titles) > nup.MAX_TITLES:
        raise ValueError('Invalid number of NUP titles')
    if len(directories) > nup.MAX_ENTRIES or len(files) > nup.MAX_ENTRIES:
        raise ValueError('Too many files or directories for NUP')

    strings = bytearray()
    names = {}

    def name_ref(name):
        if name not in names:
            encoded = name.encode('utf-8')
            names[name] = (len(strings), len(encoded))
            strings.extend(encoded)
        return names[name]

    slots = []
    dir_rows = bytearray()
    for name, children in directories:
        first = len(slots)
        for kind, index in children:
            slots.append(index if kind == 'dir' else len(directories) + index)
        dir_rows.extend(struct.pack('<IIIIQ', *name_ref(name), first, len(children), 0))
    file_names = [name_ref(name) for name, _ in files]
    children_data = struct.pack(f'<{len(slots)}I', *slots) if slots else b''
    strings_offset = 0x30 + len(titles) * 0x40 + len(dir_rows) + len(files) * 0x50 + len(children_data)
    toc_size = strings_offset + len(strings)
    if toc_size > nup.MAX_TABLE_BYTES:
        raise ValueError('NUP metadata is too large')
    blob_offset = (0x80 + toc_size + 15) & ~15

    output = Path(output)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.nup-', suffix='.tmp', dir=output.parent, delete=False) as out:
            temporary = Path(out.name)
            out.write(bytes(blob_offset))
            file_rows = bytearray()
            for (name, path), name_pair in zip(files, file_names):
                del name
                size = path.stat().st_size
                offset, stored, codec = 0, 0, 0
                digest = hashlib.sha256()
                if size:
                    padding = (-out.tell()) % 16
                    out.write(bytes(padding))
                    offset = out.tell()
                compressor = zstd.ZstdCompressor(level=3) if compress and size else None
                if compressor:
                    compressor.set_pledged_input_size(size)
                with path.open('rb') as source:
                    remaining = size
                    while remaining:
                        chunk = source.read(min(CHUNK_SIZE, remaining))
                        if not chunk:
                            raise ValueError(f'File changed during packing: {path}')
                        remaining -= len(chunk)
                        digest.update(chunk)
                        out.write(compressor.compress(chunk) if compressor else chunk)
                    if source.read(1):
                        raise ValueError(f'File changed during packing: {path}')
                if compressor:
                    out.write(compressor.flush())
                    codec = 1
                if size:
                    stored = out.tell() - offset
                if compressor and stored >= size:
                    out.seek(offset)
                    check = hashlib.sha256()
                    with path.open('rb') as source:
                        remaining = size
                        while remaining:
                            chunk = source.read(min(CHUNK_SIZE, remaining))
                            if not chunk:
                                raise ValueError(f'File changed during packing: {path}')
                            remaining -= len(chunk)
                            check.update(chunk)
                            out.write(chunk)
                        if source.read(1) or check.digest() != digest.digest():
                            raise ValueError(f'File changed during packing: {path}')
                    out.truncate()
                    stored, codec = size, 0
                file_rows.extend(struct.pack('<IIQQQ32sB15x', *name_pair, size, offset, stored, digest.digest(), codec))

            title_rows = bytearray()
            identity = hashlib.sha256()
            for title_id, version, kind, root, exefs, romfs, metadata in titles:
                meta_offset = out.tell() if metadata else 0
                out.write(metadata)
                identity.update(struct.pack('<QIB', title_id, version, kind))
                title_rows.extend(struct.pack('<QIIIIBBH IQI20x', title_id, root, exefs, romfs, version,
                                              kind, 0, 0, 0, meta_offset, len(metadata)))
            file_size = out.tell()
            toc = (struct.pack('<4sIQQQQQ', nup.TOC_MAGIC, len(titles), len(directories), len(files),
                               strings_offset, len(strings), 0)
                   + title_rows + dir_rows + file_rows + children_data + strings)
            header = struct.pack('<4sHHQQ32sQQII16s32x', nup.MAGIC, 0x80, 1, 0x80, len(toc),
                                 hashlib.sha256(toc).digest(), blob_offset, file_size, len(titles), 0,
                                 identity.digest()[:16])
            out.seek(0)
            out.write(header)
            out.write(toc)
        os.replace(temporary, output)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
