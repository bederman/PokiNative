"""Pack a base game, update and optional DLC into a standard NUP archive."""

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from compression import zstd
from pathlib import Path

from extract import GAMES, extract_program, validate_copy
from extract_romfs import HACTOOL_ERROR, LONG_HEX, UNSIGNED, copy_range, merge, private_file, write_hactool_keys
import nup_writer
from switchfs import GameFileError, load_keys, open_container, require

ROOT = Path(__file__).resolve().parent.parent


class PackerError(ValueError):
    """Error during NUP packing."""


def log(message):
    import time
    print(f'[{time.strftime("%H:%M:%S")}] {message}', flush=True)


def find_hactool():
    root = Path(__file__).resolve().parent.parent
    executable = 'hactool.exe' if os.name == 'nt' else 'hactool'
    for path in (root / 'toolchain' / 'hactool' / executable, root / 'bin' / executable):
        if path.is_file():
            return path
    result = shutil.which('hactool')
    if result:
        return Path(result)
    raise PackerError(f'hactool not found at {root / "toolchain" / "hactool" / executable} or in PATH; repair Setup')


def run_hactool(hactool, args, title_keys=None):
    env = os.environ.copy()
    if title_keys is not None:
        env['MNG_TITLE_KEYS'] = str(title_keys)
    result = subprocess.run([str(hactool), *map(str, args)], env=env, capture_output=True,
                            encoding='utf-8', errors='replace')
    text = LONG_HEX.sub('<hex removed>', result.stdout + result.stderr)
    problems = [line.strip() for line in text.splitlines()
                if not UNSIGNED.match(line) and HACTOOL_ERROR.search(line)]
    if result.returncode or problems:
        details = '; '.join(problems[:5]) if problems else 'no error details'
        raise PackerError(f'hactool failed (exit code {result.returncode}): {details}')


def write_tickets(path, tickets):
    with private_file(path) as output:
        for rights, key in tickets.items():
            output.write(f'{rights.hex()} = {key.hex()}\n')


def metadata_versions(container, ncas, hactool, keys_file, title_keys, work):
    """Read title IDs and versions from the container's content metadata NCAs."""
    versions = {}
    for index, nca in enumerate(n for n in ncas if n.content_type == 1):
        part = work / f'meta-{index}.nca'
        directory = work / f'meta-{index}'
        directory.mkdir()
        copy_range(container, nca.offset, nca.size, part, 'metadata')
        run_hactool(hactool, ['-x', '-y', '--disablekeywarns', '--suppresskeys', '-k', keys_file,
                              f'--section0dir={directory}', part], title_keys)
        for cnmt in directory.rglob('*.cnmt'):
            with cnmt.open('rb') as source:
                header = source.read(0x20)
            require(len(header) == 0x20, f'{container.name}: truncated content metadata')
            title_id, version, kind = struct.unpack_from('<QIB', header)
            if kind not in (0x80, 0x81, 0x82):
                continue
            require(title_id not in versions or versions[title_id] == version,
                    f'{container.name}: conflicting versions for title {title_id:016X}')
            versions[title_id] = version
        part.unlink()
    return versions


def version_for(versions, title_id, container):
    require(title_id in versions, f'{container.name}: content metadata for title {title_id:016X} not found')
    return versions[title_id]


def require_files(directory, label):
    require(any(p.is_file() for p in directory.rglob('*')), f'hactool did not extract {label}')


def pack_to_nup(output, base, update, dlcs, keys_path, compress, dlc_ids=None):
    for path in (base, update, *dlcs, keys_path):
        require(path.is_file(), f'File not found: {path}')
    require(output.resolve() not in {p.resolve() for p in (base, update, *dlcs, keys_path)},
            'The output cannot be one of the input files')
    require(output.parent.is_dir(), f'Output folder not found: {output.parent}')
    require(dlc_ids is None or len(dlc_ids) == len(dlcs), '--dlc and --dlc-id must have the same count')
    hactool = find_hactool()
    keys = load_keys(keys_path)
    game_dir = ROOT / 'game'
    game_dir.mkdir(exist_ok=True)

    with tempfile.TemporaryDirectory(prefix='pack-nup-', dir=game_dir) as temporary:
        work = Path(temporary)
        keys_file = work / 'hactool.keys'
        write_hactool_keys(keys_path, keys_file)
        package_root = work / 'packages'
        base_dir = package_root / 'base'
        update_dir = package_root / 'update'
        base_dir.mkdir(parents=True)
        update_dir.mkdir()
        report = lambda message='': log(message)

        log('Reading base game and update...')
        base_program, _ = extract_program(report, 'Base game', base, keys, base_dir, update=False)
        update_program, _ = extract_program(report, 'Update', update, keys, update_dir, update=True)
        app_id = base_program.title_id
        require(app_id in GAMES, f'Unsupported game title ID {app_id:016X}')
        _, base_tickets, base_ncas = open_container(base, keys)
        _, update_tickets, update_ncas = open_container(update, keys)
        update_ids = {n.title_id for n in update_ncas}
        validate_copy(app_id, update_ids)
        require(update_ids <= {app_id, app_id | 0x800}, 'The update contains content from another game')
        require(update_program.title_id in (app_id, app_id | 0x800), 'Update program belongs to another game')

        def versions(container, ncas, tickets, name):
            folder = work / name
            folder.mkdir()
            ticket_file = folder / 'title.keys'
            write_tickets(ticket_file, tickets)
            return metadata_versions(container, ncas, hactool, keys_file, ticket_file, folder)

        base_version = version_for(versions(base, base_ncas, base_tickets, 'base-meta'), app_id, base)
        update_version = version_for(versions(update, update_ncas, update_tickets, 'update-meta'),
                                     app_id | 0x800, update)
        require(update_version > base_version, 'Update version must be newer than the base game')

        log('Extracting the base RomFS...')
        base_ticket_file = work / 'base.keys'
        write_tickets(base_ticket_file, base_tickets)
        base_nca = work / 'base.nca'
        copy_range(base, base_program.offset, base_program.size, base_nca, 'base game')
        base_romfs = base_dir / 'romfs'
        base_romfs.mkdir()
        run_hactool(hactool, ['-x', '-y', '--disablekeywarns', '--suppresskeys', '-k', keys_file,
                              f'--romfsdir={base_romfs}', base_nca], base_ticket_file)
        require_files(base_romfs, 'base RomFS')
        base_nca.unlink()

        log('Merging the update RomFS...')
        merge(base, update, keys_path, keys, work / 'merged', hactool=hactool)
        log('Extracting the merged update RomFS...')
        update_romfs = update_dir / 'romfs'
        update_romfs.mkdir()
        run_hactool(hactool, ['-t', 'romfs', '-x', f'--romfsdir={update_romfs}', work / 'merged' / 'romfs.bin'])
        require_files(update_romfs, 'update RomFS')

        packages = [(app_id, base_version, 0, base_dir), (app_id, update_version, 1, update_dir)]
        found = set()
        for number, dlc in enumerate(dlcs):
            log(f'Reading DLC {number + 1}...')
            _, tickets, ncas = open_container(dlc, keys)
            versions_by_id = versions(dlc, ncas, tickets, f'dlc-meta-{number}')
            title_keys = work / f'dlc-{number}.keys'
            write_tickets(title_keys, tickets)
            content = [n for n in ncas if n.content_type == 5]
            require(content, f'{dlc.name}: no add-on content found')
            if dlc_ids is not None:
                require(dlc_ids[number] in {n.title_id for n in content},
                        f'{dlc.name}: requested DLC title ID was not found')
            for nca in content:
                title_id = nca.title_id
                require(app_id + 0x1000 < title_id < app_id + 0x2000,
                        f'{dlc.name}: DLC title {title_id:016X} does not belong to this game')
                require(title_id not in found, f'Duplicate DLC title {title_id:016X}')
                found.add(title_id)
                version = version_for(versions_by_id, title_id, dlc)
                directory = package_root / f'dlc-{title_id:016X}' / 'romfs'
                directory.mkdir(parents=True)
                part = work / 'dlc.nca'
                copy_range(dlc, nca.offset, nca.size, part, f'DLC {title_id:016X}')
                run_hactool(hactool, ['-x', '-y', '--disablekeywarns', '--suppresskeys', '-k', keys_file,
                                      f'--romfsdir={directory}', part], title_keys)
                require_files(directory, f'DLC {title_id:016X}')
                part.unlink()
                packages.append((title_id, version, 2, directory.parent))

        log(f'Writing {len(packages)} NUP titles...')
        nup_writer.write_package(output, packages, compress)
        log(f'NUP created: {output} ({output.stat().st_size / 2**20:.1f} MiB)')
        log('Cleaning up temporary files...')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--update', type=Path, required=True)
    parser.add_argument('--dlc', type=Path, nargs='*', default=[])
    parser.add_argument('--dlc-id', type=lambda value: int(value, 16), nargs='*',
                        help='Optional expected DLC title ID for each DLC file (hex)')
    parser.add_argument('--keys', type=Path, required=True)
    parser.add_argument('--compress', action='store_true')
    args = parser.parse_args()
    try:
        pack_to_nup(args.output, args.base, args.update, args.dlc, args.keys, args.compress, args.dlc_id)
    except (PackerError, GameFileError, ValueError, OSError, zstd.ZstdError) as error:
        parser.exit(1, f'error: {error}\n')


if __name__ == '__main__':
    main()
