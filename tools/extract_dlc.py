"""Unpack DLC from NSP files or NUP titles into game/dlc/<index>/ for runtime/fs_host.c (MountAddOnContent).

Scarlet/Violet's DLC NSPs are small: the expansions' data ships in the update, and the add-on content itself is a
PublicData NCA with a little RomFS that tells the game the content is owned. Its title ID is the application's
+ 0x1000 + index (Violet 01008F6008C5E000: 01008F6008C5F001 is index 1). For each PublicData NCA in a separate DLC
NSP, this tool copies the NCA out of its container into game/tmp, gives hactool (tools/build_hactool.py) the NSP's
title key and a cleaned copy of prod.keys through private files, and lets it write the RomFS files to
game/dlc/<index>/. The runtime lists the indices it finds there to the game (nn::aoc) and mounts the folder when asked.

An NUP package's matching add-on titles are unpacked directly from their RomFS trees. Separate DLC NSP files remain
supported; duplicate indices between the NUP and separate files are rejected. Prints indices, file counts and sizes
only. Key values never appear.

    .venv\\Scripts\\python tools\\extract_dlc.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract import base_id, load_config  # noqa: E402
from extract_romfs import HACTOOL, LONG_HEX, copy_range, private_file, say, write_hactool_keys  # noqa: E402
import nup  # noqa: E402
from switchfs import GameFileError, load_keys, open_container, require  # noqa: E402

OUT = ROOT / 'game' / 'dlc'
PUBLIC_DATA = 5


def main():
    base_path, _, dlc_paths, keys_path = load_config(ROOT / 'config.local.toml')
    keys = load_keys(keys_path) if keys_path else None   # None only for a NUP without DLC files (load_config)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    found_indices = set()
    nup_indices = set()
    if base_path.suffix.lower() == '.nup':
        with nup.Package(base_path) as package:
            app_id = package.game_title()['id']
            titles = package.dlc_titles(app_id)
            for index, title in titles:
                count, size = package.extract_tree(title['romfs'], OUT / str(index))
                found_indices.add(index)
                nup_indices.add(index)
                say(f'DLC {index} from NUP: {count} files, {size / 1024:.0f} KiB in game/dlc/{index}')
    if not dlc_paths and not found_indices:
        say('No DLC given: nothing to unpack.')
        return
    if not dlc_paths:
        say(f'Found {len(found_indices)} DLC title(s) in the NUP package.')
        return
    tmp = ROOT / 'game' / 'tmp-dlc'
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    found = 0
    try:
        write_hactool_keys(keys_path, tmp / 'hactool.keys')
        for path in dlc_paths:
            _, tickets, ncas = open_container(Path(path), keys)
            with private_file(tmp / f'title-{found}.keys') as f:
                for rights, key in tickets.items():
                    f.write(f'{rights.hex()} = {key.hex()}\n')
            for nca in ncas:
                if nca.content_type != PUBLIC_DATA:
                    continue
                index = nca.title_id - base_id(nca.title_id) - 0x1000
                require(0 < index < 0x1000, f'{Path(path).name}: add-on content with an unexpected title ID')
                require(index not in nup_indices, f'DLC index {index} is present in both the NUP package and a separate DLC file')
                out = OUT / str(index)
                out.mkdir(parents=True, exist_ok=True)
                part = tmp / f'aoc{index}.nca'
                copy_range(path, nca.offset, nca.size, part, f'DLC {index}')
                command = [str(HACTOOL), '-x', '--disablekeywarns', '--suppresskeys', '-k', str(tmp / 'hactool.keys'),
                           f'--romfsdir={out}', str(part)]
                run = subprocess.run(command, env=dict(os.environ, MNG_TITLE_KEYS=str(tmp / f'title-{found}.keys')),
                                     capture_output=True, encoding='utf-8', errors='replace')
                log = LONG_HEX.sub('<hex removed>', run.stdout + run.stderr)
                (ROOT / 'game' / 'report').mkdir(parents=True, exist_ok=True)
                (ROOT / 'game' / 'report' / f'hactool-dlc{index}.log').write_text(log, encoding='utf-8')
                files = [p for p in out.rglob('*') if p.is_file()]
                require(run.returncode == 0 and files, f'hactool could not unpack DLC {index} '
                        f'(exit code {run.returncode}; see game/report/hactool-dlc{index}.log)')
                size = sum(p.stat().st_size for p in files)
                say(f'DLC {index}: {len(files)} files, {size / 1024:.0f} KiB in game/dlc/{index}')
                found += 1
        if not found and not found_indices:
            say('The DLC files hold no add-on content data (PublicData NCA).')
        elif found_indices:
            say(f'Prepared {len(found_indices)} DLC title(s).')
    except (GameFileError, nup.NupError) as e:
        sys.exit(f'error: {e}')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
