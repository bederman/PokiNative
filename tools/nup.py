"""Read RecompLauncher NUP packages without copying game data into the repository."""

import hashlib
import os
import shutil
import struct
import tempfile
from pathlib import Path

MAGIC = b'NUP\x01'
TOC_MAGIC = b'TOC\x01'
NONE = 0xFFFFFFFF
MAX_TITLES = 64
MAX_ENTRIES = 1 << 20
MAX_TABLE_BYTES = 64 << 20
CHUNK_SIZE = 1 << 20
GAMES = {0x01008F6008C5E000: 'Pokemon Violet', 0x0100A3D008C5C000: 'Pokemon Scarlet'}


class NupError(ValueError):
    """A malformed or unsupported NUP package."""


def _read_at(file, length, offset, size):
    if offset < 0 or size < 0 or offset > length or size > length - offset:
        raise NupError('the NUP package has a truncated or out-of-bounds table')
    file.seek(offset)
    data = file.read(size)
    if len(data) != size:
        raise NupError('the NUP package ended while reading its tables')
    return data


def _safe_name(raw):
    try:
        name = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise NupError('the NUP package contains a name that is not UTF-8') from None
    if not name or name in ('.', '..') or any(c in name for c in ('/', '\\', ':', '\0')):
        raise NupError('the NUP package contains an unsafe file or folder name')
    return name


class Package:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise NupError(f'NUP package not found: {self.path}')
        self.file = self.path.open('rb')
        try:
            self.length = self.path.stat().st_size
            self._read_tables()
        except Exception:
            self.file.close()
            raise

    def close(self):
        self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _read_tables(self):
        head = _read_at(self.file, self.length, 0, 0xB0)
        if head[:4] != MAGIC:
            raise NupError('the selected file is not a RecompLauncher NUP package')
        declared_size = struct.unpack_from('<Q', head, 0x40)[0]
        if declared_size and self.length < declared_size:
            raise NupError('the NUP package is incomplete according to its header')

        toc = head[0x80:0xB0]
        if toc[:4] != TOC_MAGIC:
            raise NupError('the NUP package table of contents is invalid')
        title_count = struct.unpack_from('<I', toc, 4)[0]
        dir_count, file_count, strings_offset, strings_size = struct.unpack_from('<QQQQ', toc, 8)
        if not 0 < title_count <= MAX_TITLES or not 0 < dir_count <= MAX_ENTRIES or file_count > MAX_ENTRIES:
            raise NupError('the NUP package table of contents has unreasonable entry counts')

        self.titles_offset = 0xB0
        self.dirs_offset = self.titles_offset + 0x40 * title_count
        self.files_offset = self.dirs_offset + 24 * dir_count
        self.children_offset = self.files_offset + 80 * file_count
        self.strings_offset = 0x80 + strings_offset
        if self.strings_offset > self.length or strings_size > self.length - self.strings_offset:
            raise NupError('the NUP package names table is out of bounds')
        if self.children_offset > self.strings_offset or (self.strings_offset - self.children_offset) % 4:
            raise NupError('the NUP package child table is malformed')
        child_count = (self.strings_offset - self.children_offset) // 4
        table_bytes = 0x40 * title_count + 24 * dir_count + 80 * file_count + 4 * child_count + strings_size
        if table_bytes > MAX_TABLE_BYTES:
            raise NupError('the NUP package metadata is too large to process safely')

        self.dir_count = dir_count
        self.file_count = file_count
        self.child_count = child_count
        self.strings_size = strings_size
        self.titles = []
        raw_titles = _read_at(self.file, self.length, self.titles_offset, 0x40 * title_count)
        for i in range(title_count):
            offset = 0x40 * i
            title_id, root, exefs, romfs, version = struct.unpack_from('<QIIII', raw_titles, offset)
            self.titles.append({
                'id': title_id,
                'root': root,
                'exefs': exefs,
                'romfs': romfs,
                'version': version,
            })
        self.dirs = _read_at(self.file, self.length, self.dirs_offset, 24 * dir_count)
        self.files = _read_at(self.file, self.length, self.files_offset, 80 * file_count)
        raw_children = _read_at(self.file, self.length, self.children_offset, 4 * child_count)
        self.children = struct.unpack(f'<{child_count}I', raw_children) if child_count else ()
        self.strings = _read_at(self.file, self.length, self.strings_offset, strings_size)

    def _directory(self, index):
        if not 0 <= index < self.dir_count:
            raise NupError('the NUP package refers to an invalid folder')
        return struct.unpack_from('<IIIIQ', self.dirs, 24 * index)

    def _file(self, index):
        if not 0 <= index < self.file_count:
            raise NupError('the NUP package refers to an invalid file')
        return struct.unpack_from('<IIQQQ32sB', self.files, 80 * index)

    def _name(self, record):
        name_offset, name_length = record[:2]
        if name_length == 0 or name_offset > self.strings_size or name_length > self.strings_size - name_offset:
            raise NupError('the NUP package contains an out-of-bounds name')
        return _safe_name(self.strings[name_offset:name_offset + name_length])

    def _children(self, directory):
        _, _, first, count, _ = self._directory(directory)
        if first > self.child_count or count > self.child_count - first:
            raise NupError('the NUP package contains an out-of-bounds folder listing')
        return self.children[first:first + count]

    def _child_directory(self, directory, name):
        for node in self._children(directory):
            if node >= self.dir_count:
                continue
            record = self._directory(node)
            if self._name(record) == name:
                return node
        return None

    def _child_file(self, directory, name):
        for node in self._children(directory):
            if node < self.dir_count:
                continue
            index = node - self.dir_count
            if index >= self.file_count:
                raise NupError('the NUP package refers to an invalid child')
            record = self._file(index)
            if self._name(record) == name:
                return index
        return None

    def _validate_directory(self, index):
        if not 0 <= index < self.dir_count:
            raise NupError('the NUP package refers to an invalid game folder')
        return index

    def game_title(self):
        supported = [title for title in self.titles if title['id'] in GAMES and
                     title['exefs'] != NONE and title['romfs'] != NONE]
        games = {title['id'] for title in supported}
        if len(games) != 1:
            if not games:
                raise NupError('the NUP package has no supported Scarlet or Violet title with ExeFS and RomFS')
            raise NupError('the NUP package contains both Scarlet and Violet; select a package for one edition')
        app_id = next(iter(games))
        latest_version = max(title['version'] for title in supported if title['id'] == app_id)
        latest = [title for title in supported if title['id'] == app_id and title['version'] == latest_version]
        if len(latest) != 1:
            raise NupError('the NUP package has more than one game title at its newest version')
        title = latest[0]
        self._validate_directory(title['exefs'])
        self._validate_directory(title['romfs'])
        if self._child_file(title['exefs'], 'main') is None or self._child_file(title['exefs'], 'main.npdm') is None:
            raise NupError('the NUP package game title is missing exefs/main or exefs/main.npdm')
        return title

    def dlc_titles(self, app_id):
        selected = {}
        for title in self.titles:
            if title['romfs'] == NONE:
                continue
            title_id = title['id']
            if title_id < app_id + 0x1000 or title_id >= app_id + 0x2000:
                continue
            index = title_id - app_id - 0x1000
            if index <= 0 or index >= 0x1000:
                continue
            if index not in selected or title['version'] > selected[index]['version']:
                self._validate_directory(title['romfs'])
                selected[index] = title
            elif title['version'] == selected[index]['version']:
                raise NupError(f'the NUP package has more than one DLC title at index {index}')
        return sorted(selected.items())

    def _file_chunks(self, file_index):
        name_offset, name_length, size, data_offset, stored_size, expected_hash, codec = self._file(file_index)
        del name_offset, name_length
        if data_offset > self.length or stored_size > self.length - data_offset:
            raise NupError('a NUP file points past the end of the package')
        self.file.seek(data_offset)
        digest = hashlib.sha256()
        if codec == 0:
            if stored_size < size:
                raise NupError('a stored NUP file is shorter than its declared size')
            remaining = size
            while remaining:
                chunk = self.file.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise NupError('a stored NUP file ended early')
                remaining -= len(chunk)
                digest.update(chunk)
                yield chunk
            if digest.digest() != expected_hash:
                raise NupError('a stored NUP file does not match its SHA-256 hash')
            return
        if codec != 1:
            raise NupError(f'the NUP package uses an unsupported compression method ({codec})')
        try:
            from compression import zstd
        except ImportError:
            raise NupError('NUP compressed files need Python 3.14 or newer with compression.zstd') from None

        bounded = _LimitedReader(self.file, stored_size)
        produced = 0
        with zstd.ZstdFile(bounded, 'rb') as reader:
            while True:
                try:
                    chunk = reader.read(min(CHUNK_SIZE, max(1, size - produced + 1)))
                except (zstd.ZstdError, EOFError) as e:
                    raise NupError(f'a compressed NUP file could not be decoded: {e}') from None
                if not chunk:
                    break
                produced += len(chunk)
                if produced > size:
                    raise NupError('a decompressed NUP file exceeds its declared size')
                digest.update(chunk)
                yield chunk
        if produced != size:
            raise NupError('a decompressed NUP file is shorter than its declared size')
        if digest.digest() != expected_hash:
            raise NupError('a decompressed NUP file does not match its SHA-256 hash')

    def _tree_files(self, directory):
        output = []
        visited_dirs, visited_files = set(), set()

        def walk(current, prefix, depth):
            if depth > 64 or current in visited_dirs:
                raise NupError('the NUP package contains a cyclic or excessively deep folder tree')
            visited_dirs.add(current)
            names = set()
            for node in self._children(current):
                is_directory = node < self.dir_count
                index = node if is_directory else node - self.dir_count
                if not is_directory and index >= self.file_count:
                    raise NupError('the NUP package refers to an invalid child')
                record = self._directory(index) if is_directory else self._file(index)
                name = self._name(record)
                folded = name.casefold()
                if folded in names:
                    raise NupError('the NUP package contains duplicate names in one folder')
                names.add(folded)
                child_path = f'{prefix}/{name}' if prefix else name
                if is_directory:
                    walk(index, child_path, depth + 1)
                else:
                    if index in visited_files:
                        raise NupError('the NUP package lists one file more than once')
                    visited_files.add(index)
                    output.append((child_path, index))

        walk(directory, '', 0)
        return sorted(output, key=lambda item: item[0].encode('utf-8'))

    def extract_tree(self, directory, destination):
        destination = Path(destination)
        files = self._tree_files(directory)
        if destination.exists():
            if destination.is_symlink():
                raise NupError('refusing to write through a symbolic link')
            shutil.rmtree(destination)
        destination.mkdir(parents=True)
        total_size = 0
        for relative, index in files:
            path = destination.joinpath(*relative.split('/'))
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, prefix='nup-', delete=False) as output:
                    temporary = Path(output.name)
                    for chunk in self._file_chunks(index):
                        output.write(chunk)
                        total_size += len(chunk)
                os.replace(temporary, path)
            finally:
                if temporary is not None and temporary.exists():
                    temporary.unlink()
        return len(files), total_size

    def pack_romfs(self, directory, image_path, index_path):
        files = self._tree_files(directory)
        image_path = Path(image_path)
        index_path = Path(index_path)
        image_path.parent.mkdir(parents=True, exist_ok=True)
        temp_image = None
        entries = []
        digest = hashlib.sha256()
        offset = 0
        try:
            with tempfile.NamedTemporaryFile(dir=image_path.parent, prefix='romfs-', delete=False) as image:
                temp_image = Path(image.name)
                for relative, index in files:
                    size = 0
                    for chunk in self._file_chunks(index):
                        image.write(chunk)
                        digest.update(chunk)
                        offset += len(chunk)
                        size += len(chunk)
                    entries.append({'path': relative, 'offset': offset - size, 'size': size})
            os.replace(temp_image, image_path)
        finally:
            if temp_image is not None and temp_image.exists():
                temp_image.unlink()
        manifest = {
            'status': 'pass',
            'integrity': 'NUP table bounds, file SHA-256 hashes, and decompressed sizes verified',
            'romfs_size': offset,
            'romfs_sha256': digest.hexdigest(),
            'files': entries,
        }
        temp_manifest = index_path.with_suffix(index_path.suffix + '.tmp')
        temp_manifest.write_text(__import__('json').dumps(manifest, indent=1) + '\n', encoding='utf-8')
        os.replace(temp_manifest, index_path)
        return len(files), offset, digest.hexdigest()


class _LimitedReader:
    def __init__(self, file, remaining):
        self.file = file
        self.remaining = remaining

    def read(self, size=-1):
        if self.remaining <= 0:
            return b''
        if size < 0 or size > self.remaining:
            size = self.remaining
        data = self.file.read(size)
        self.remaining -= len(data)
        return data


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('package', type=Path)
    args = parser.parse_args()
    try:
        with Package(args.package) as package:
            title = package.game_title()
            app_id = title["id"]
            print(f'{GAMES[app_id]} title {app_id:016X}, version {title["version"]}')
            dlc = package.dlc_titles(app_id)
            print(f'DLC titles: {len(dlc)}')
            print(f'\nAll titles in NUP ({len(package.titles)} total):')
            for i, t in enumerate(package.titles):
                is_base = t['id'] == app_id
                is_dlc = app_id + 0x1000 <= t['id'] < app_id + 0x2000
                type_label = "BASE" if is_base else ("DLC" if is_dlc else "OTHER")
                has_romfs = "✓" if t['romfs'] != NONE else "✗"
                has_exefs = "✓" if t['exefs'] != NONE else "✗"
                print(f"  [{i}] ID: {t['id']:016X} v{t['version']:3d} RomFS:{has_romfs} ExeFS:{has_exefs} [{type_label}]")
    except (NupError, OSError) as error:
        parser.exit(1, f'error: {error}\n')


if __name__ == '__main__':
    main()
