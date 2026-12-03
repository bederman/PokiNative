# Shared AI Agent Instructions

These are the canonical repository rules for Copilot and other AI coding agents. `CLAUDE.md` points here so the tools use one shared rule set. At the start of each session, read `docs/roadmap.md` and `docs/progress.md` as well.

## Project

KarPur / PokiNative statically recompiles the Nintendo Switch ARM64 code of *Pokémon Scarlet & Violet* into a native Windows x86-64 executable, with an experimental Linux build and Vulkan renderer.

- Main technologies: C and generated C, C++, Python, C#/.NET, Vulkan, and GitHub Actions.
- Python requirement: 3.14 or newer. Prefer the standard-library `compression.zstd` over third-party packages where it suffices.
- Player builds are made on the player's PC from their own game files with the launcher. Never assume a game dump or keys are available in the agent workspace.
- The runtime syntax check is `python tools/check_compile.py`. Focused Python tests are under `tests/`; CI's test commands are listed in `.github/workflows/check.yml`.
- Before a commit, run `python tools/check_content.py --staged`. Before a launcher release, run `python tools/check_launcher.py` and complete `docs/launcher-checks.md`.

## Communication and work

- Always respond in English, regardless of the language in repository files or history. Keep explanations concise, direct, and actionable.
- The maintainer is a beginner and uses Windows. Explain commands one at a time in separate code blocks and state the expected output. Assume only the tools installed by `docs/setup-windows.md`.
- Make focused changes that address the request; preserve existing behavior and conventions, and avoid unrelated edits. Read enough context first and validate the behavior changed.
- When changing launcher behavior or UI, review both the Windows launcher and the Linux launcher. Apply the corresponding change to both when the feature exists or makes sense on both platforms. If a change is platform-specific or not applicable, note why.
- Update directly related documentation. Record decisions and completed work in `docs/progress.md`: files changed, behavior changed, verification, limitations, and the exact next step.
- Do not use vague completion notes such as "fixed" or "updated" without saying what changed and how it was verified.
- Do not modify build workflows, release scripts, or configuration files unless explicitly requested.
- When work is ready for GitHub Desktop, provide a **GitHub Desktop Summary** and **GitHub Desktop Description** covering changed files, behavior, verification, and any remaining limitation or next step.

## Game-content boundary

This is a public repository and must never contain game content.

- The maintainer's game and key paths are in ignored `config.local.toml`. Tools may read keys locally, but key values must never appear in output, logs, commands, or files.
- Extracted and generated content belongs only under ignored `game/`, `build/`, or `generated/` directories.
- Every file emitted by the code generator must carry the `GENERATED_MARKER` recognized by `tools/check_content.py`.
- Tools intended for the maintainer must print useful reports (such as versions, hashes, sizes, counts, addresses, symbol names, or errors), never game bytes or key values.
- Never commit build artifacts, temporary files, caches, or bytecode such as `__pycache__/`, `*.pyc`, or `build/`.

## Code and third-party material

- Generated C is never edited by hand; change its generator. Generated C uses Clang and GNU extensions such as `__int128` and `musttail`; MSVC `cl.exe` cannot build it.
- Reuse only MIT-, BSD-, ISC-, zlib-, or Apache-2.0-licensed code. Keep its license header and add its upstream commit to `THIRD_PARTY_NOTICES.md`.
- GPL projects such as yuzu or suyu may be read for behavioral reference; write original code rather than copying from them.
- Put upstream reference checkouts in ignored `refs/`, never in the public repository.
- Follow existing formatting, naming, and directory structure. Prefer clear maintainable code over clever shortcuts. Add comments only to explain non-obvious behavior and why it exists.

## Writing and commits

- Keep code, comments, commit messages, `CLAUDE.md`, `README.md`, `docs/roadmap.md`, and `docs/progress.md` in English. The historical German log through 2026-11-08 remains in `docs/progress-archive-de.md`.
- Guides for the maintainer, including `docs/setup-windows.md`, `docs/launcher.md`, and `docs/launcher-checks.md`, must be in English.
- Commit messages are plain sentences without type prefixes.
