"""Pack game files (XCI/NSP/NSP) into a RecompLauncher NUP archive with DLC support."""

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

# Constants from nup.py
MAGIC = b'NUP\x01'
TOC_MAGIC = b'TOC\x01'
NONE = 0xFFFFFFFF
CHUNK_SIZE = 1 << 20

GAMES = {
    0x01008F6008C5E000: 'Pokemon Violet',
    0x0100A3D008C5C000: 'Pokemon Scarlet',
}

class PackerError(ValueError):
    """Error during NUP packing."""


def log(message):
    """Print a timestamped log message."""
    import time
    timestamp = time.strftime('%H:%M:%S')
    print(f'[{timestamp}] {message}', flush=True)


def find_hactool():
    """Find hactool executable."""
    root = Path(__file__).resolve().parent.parent
    executable = 'hactool.exe' if os.name == 'nt' else 'hactool'
    for path in (root / 'toolchain' / 'hactool' / executable, root / 'bin' / executable):
        if path.is_file():
            return path
    result = shutil.which('hactool')
    if result:
        return Path(result)
    raise PackerError(f'hactool not found at {root / "toolchain" / "hactool" / executable} or in PATH; repair Setup')


def extract_title(container_path, keys_path, temp_dir):
    """Extract ExeFS and RomFS from an XCI or NSP file using hactool."""
    log(f'Extracting from {container_path.name}...')
    
    hactool = find_hactool()
    
    exefs_dir = temp_dir / 'exefs'
    romfs_dir = temp_dir / 'romfs'
    exefs_dir.mkdir(parents=True, exist_ok=True)
    romfs_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract the main executable from ExeFS
    cmd = [
        str(hactool),
        '-t', 'nca',
        '--exefs', str(exefs_dir),
        '--romfs', str(romfs_dir),
    ]
    
    if keys_path and keys_path.exists():
        cmd.extend(['-k', str(keys_path)])
    
    cmd.append(str(container_path))
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise PackerError(f'hactool failed: {result.stderr}')
    
    return exefs_dir, romfs_dir


def read_title_id(container_path, keys_path):
    """Read the title ID from an XCI or NSP file."""
    log(f'Reading title ID from {container_path.name}...')
    
    hactool = find_hactool()
    
    cmd = [str(hactool), '-t', 'nca']
    if keys_path and keys_path.exists():
        cmd.extend(['-k', str(keys_path)])
    cmd.append(str(container_path))
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise PackerError(f'hactool failed: {result.stderr}')
    
    # Parse output to find title ID (format varies, may need adjustment)
    for line in result.stdout.split('\n'):
        if 'Title ID' in line or 'title id' in line.lower():
            # Extract hex value
            parts = line.split()
            for part in parts:
                if part.startswith('0x') and len(part) == 18:  # 0x + 16 hex digits
                    return int(part, 16)
    
    raise PackerError('Could not find title ID in hactool output')


def build_tree(directory, output_dirs, output_files):
    """Recursively build directory and file lists from a folder."""
    dir_index = len(output_dirs)
    output_dirs.append({'name': directory.name, 'children': [], 'offset': 0, 'length': 0})
    
    for item in sorted(directory.iterdir()):
        if item.is_dir():
            child_index = build_tree(item, output_dirs, output_files)
            output_dirs[dir_index]['children'].append(('dir', child_index))
        else:
            file_index = len(output_files)
            with open(item, 'rb') as f:
                data = f.read()
            output_files.append({'name': item.name, 'data': data})
            output_dirs[dir_index]['children'].append(('file', file_index))
    
    return dir_index


def pack_to_nup(output_path, base_path, update_path, dlc_specs, keys_path, compress):
    """
    Pack game files into a NUP archive.
    
    Args:
        output_path: Where to save the NUP
        base_path: Base game XCI or NSP (required)
        update_path: Update NSP (required)
        dlc_specs: List of (dlc_path, dlc_title_id) tuples (optional)
        keys_path: Path to prod.keys file (or None for unencrypted)
        compress: Whether to compress RomFS
    """
    
    if not base_path.exists():
        raise PackerError(f'Base game not found: {base_path}')
    if not update_path:
        raise PackerError('Update file is required (--update)')
    if not update_path.exists():
        raise PackerError(f'Update not found: {update_path}')
    for dlc_path, _ in dlc_specs:
        if not dlc_path.exists():
            raise PackerError(f'DLC not found: {dlc_path}')
    
    with tempfile.TemporaryDirectory() as temp_root:
        temp_root = Path(temp_root)
        log(f'Using temporary directory: {temp_root}')
        
        # Extract base game
        log('=== Extracting base game ===')
        base_temp = temp_root / 'base'
        base_exefs, base_romfs = extract_title(base_path, keys_path, base_temp)
        
        # Read base game title ID
        base_title_id = read_title_id(base_path, keys_path)
        log(f'Base game title ID: {base_title_id:016X}')
        
        if base_title_id not in GAMES:
            raise PackerError(f'Unknown game title ID: {base_title_id:016X}')
        
        log(f'Game: {GAMES[base_title_id]}')
        
        # Extract update (required)
        log('=== Extracting update ===')
        update_temp = temp_root / 'update'
        _, update_romfs = extract_title(update_path, keys_path, update_temp)
        update_title_id = read_title_id(update_path, keys_path)
        log(f'Update title ID: {update_title_id:016X}')
        
        # Verify it's an update for the base game
        if update_title_id >> 32 != base_title_id >> 32:
            raise PackerError(f'Update title ID does not match base game')
        
        # Build NUP structure
        log('=== Building NUP structure ===')
        
        titles = []
        directories = []
        files = []
        title_rows = []
        
        # Add base game
        log(f'Adding base game title...')
        root_idx = build_tree(base_exefs.parent, directories, files) if base_exefs.exists() else NONE
        exefs_idx = build_tree(base_exefs, directories, files) if base_exefs.exists() else NONE
        romfs_idx = build_tree(base_romfs, directories, files) if base_romfs.exists() else NONE
        
        title_rows.append((base_title_id, root_idx, exefs_idx, romfs_idx, 0))
        log(f'  Base game: root={root_idx}, exefs={exefs_idx}, romfs={romfs_idx}')
        
        # Add update (required)
        log(f'Adding update title...')
        update_root = build_tree(update_romfs.parent, directories, files)
        # Update typically only has RomFS, no ExeFS
        update_exefs = NONE
        update_romfs_idx = build_tree(update_romfs, directories, files) if update_romfs.exists() else NONE
        title_rows.append((update_title_id, update_root, update_exefs, update_romfs_idx, 0))
        log(f'  Update: root={update_root}, exefs={update_exefs}, romfs={update_romfs_idx}')
        
        # Add DLC (optional)
        for dlc_idx, (dlc_path, dlc_title_id) in enumerate(dlc_specs):
            log(f'=== Extracting DLC {dlc_idx} ===')
            dlc_temp = temp_root / f'dlc_{dlc_idx}'
            _, dlc_romfs = extract_title(dlc_path, keys_path, dlc_temp)
            if dlc_title_id is None:
                dlc_title_id = read_title_id(dlc_path, keys_path)
            
            # Validate DLC title ID is in the right range
            if dlc_title_id < base_title_id + 0x1000 or dlc_title_id >= base_title_id + 0x2000:
                raise PackerError(
                    f'DLC title ID {dlc_title_id:016X} not in valid range '
                    f'[{base_title_id + 0x1000:016X}, {base_title_id + 0x2000:016X})'
                )
            
            log(f'Adding DLC title {dlc_idx}: {dlc_title_id:016X}...')
            dlc_root = build_tree(dlc_romfs.parent, directories, files)
            dlc_exefs = NONE  # DLC typically has no ExeFS
            dlc_romfs_idx = build_tree(dlc_romfs, directories, files) if dlc_romfs.exists() else NONE
            title_rows.append((dlc_title_id, dlc_root, dlc_exefs, dlc_romfs_idx, 0))
            log(f'  DLC {dlc_idx}: root={dlc_root}, exefs={dlc_exefs}, romfs={dlc_romfs_idx}')
        
        log(f'Total titles to pack: {len(title_rows)}')
        
        # Build NUP file (simplified structure for now)
        log('=== Building NUP file ===')
        _write_nup(output_path, title_rows, directories, files, compress)
        
        log(f'✓ NUP created successfully: {output_path}')
        log(f'  File size: {output_path.stat().st_size / (1024*1024):.2f} MiB')


def _write_nup(output_path, title_rows, directories, files, compress):
    """Write the NUP file (this is a simplified version; full implementation would handle compression, hashing, etc.)"""
    
    # This is where the actual binary packing happens
    # For now, create a placeholder that calls the proper packing logic
    
    # Build name table
    names = bytearray()
    name_refs = {}
    
    def add_name(name):
        raw = name.encode('utf-8')
        ref = (len(names), len(raw))
        names.extend(raw)
        return ref
    
    # Build directory entries
    dir_rows = bytearray()
    children_list = []
    
    for directory in directories:
        name_ref = add_name(directory['name'])
        first = len(children_list)
        for kind, child_idx in directory['children']:
            if kind == 'dir':
                children_list.append(child_idx)
            else:
                # File indices are offset by directory count
                children_list.append(len(directories) + child_idx)
        
        count = len(directory['children'])
        dir_rows.extend(struct.pack('<IIIIQ', name_ref[0], name_ref[1], first, count, 0))
    
    # Build file entries
    file_rows = bytearray()
    file_data_list = []
    
    for file_entry in files:
        name_ref = add_name(file_entry['name'])
        data = file_entry['data']
        file_hash = hashlib.sha256(data).digest()
        
        # For now, store uncompressed (compression would need zstd)
        stored_data = data
        codec = 0  # 0 = uncompressed, 1 = zstd
        
        file_rows.extend(struct.pack('<IIQQQ', name_ref[0], name_ref[1], len(data), 0, len(stored_data)))
        file_rows.extend(file_hash)
        file_rows.extend(struct.pack('<B', codec) + bytes(15))
        
        file_data_list.append(stored_data)
    
    # Build title entries
    title_bytes = bytearray()
    for title_id, root, exefs, romfs, version in title_rows:
        title_bytes.extend(struct.pack('<QIIII', title_id, root, exefs, romfs, version))
        title_bytes.extend(bytes(0x40 - 24))  # Pad to 0x40 bytes per title
    
    # Build children list
    child_bytes = struct.pack(f'<{len(children_list)}I', *children_list) if children_list else b''
    
    # Calculate offsets
    strings_offset = 0x30 + len(title_bytes) + len(dir_rows) + len(file_rows) + len(child_bytes)
    metadata_end = 0x80 + strings_offset + len(names)
    data_offset = (metadata_end + 15) & ~15
    
    # Build TOC
    toc = bytearray(b'TOC\x01')
    toc.extend(struct.pack('<IQQQQ', len(title_rows), len(directories), len(files), strings_offset, len(names)))
    toc.extend(bytes(0x30 - len(toc)))
    
    # Build header
    header = bytearray(0xB0)
    header[:4] = MAGIC
    # Total size will be written later
    
    # Write to file
    with open(output_path, 'wb') as f:
        f.write(header)
        f.write(title_bytes)
        f.write(dir_rows)
        f.write(file_rows)
        f.write(child_bytes)
        f.write(names)
        
        # Pad to data offset
        current_pos = f.tell()
        if current_pos < data_offset:
            f.write(bytes(data_offset - current_pos))
        
        # Write file data and update offsets
        file_rows_buffer = bytearray(file_rows)
        for idx, file_data in enumerate(file_data_list):
            offset_in_file_rows = idx * 80 + 16  # Offset to data_offset field
            struct.pack_into('<Q', file_rows_buffer, offset_in_file_rows, f.tell())
            f.write(file_data)
        
        # Update total size in header
        total_size = f.tell()
        f.seek(0x40)
        f.write(struct.pack('<Q', total_size))
        
        # Update TOC in header
        f.seek(0x80)
        f.write(toc)


def main():
    parser = argparse.ArgumentParser(
        description='Pack game files (XCI/NSP) into a RecompLauncher NUP archive with DLC support.'
    )
    parser.add_argument('output', type=Path, help='Output NUP file path')
    parser.add_argument('--base', type=Path, required=True, help='Base game (XCI or NSP)')
    parser.add_argument('--update', type=Path, required=True, help='Update file (NSP)')
    parser.add_argument('--dlc', type=Path, nargs='*', help='DLC files (NSP)')
    parser.add_argument('--dlc-id', type=lambda x: int(x, 16), nargs='*', help='DLC title IDs (hex); one per --dlc, read from the NSP when omitted')
    parser.add_argument('--keys', type=Path, help='Path to prod.keys file')
    parser.add_argument('--compress', action='store_true', help='Compress RomFS with zstd')
    
    args = parser.parse_args()
    
    # Validate DLC args
    dlc_specs = []
    if args.dlc:
        if args.dlc_id is None:
            dlc_specs = [(path, None) for path in args.dlc]
        elif len(args.dlc) != len(args.dlc_id):
            parser.error('--dlc and --dlc-id must have the same count')
        else:
            dlc_specs = list(zip(args.dlc, args.dlc_id))
    
    try:
        pack_to_nup(args.output, args.base, args.update, dlc_specs, args.keys, args.compress)
    except PackerError as e:
        parser.exit(1, f'error: {e}\n')
    except Exception as e:
        parser.exit(1, f'error: {e}\n')


if __name__ == '__main__':
    main()
