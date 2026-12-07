from __future__ import annotations

import argparse
import os
import sys
import tempfile
from importlib import resources
from pathlib import Path

NAME = "chainhome"
MARK = (
    "<!-- Written by chainhome skill install. chainhome guide replaces this file after an "
    "upgrade; delete this line to keep your own edits. -->"
)
FOLDERS = {
    "agents": Path("~/.agents/skills"),
    "claude": Path("~/.claude/skills"),
    "gemini": Path("~/.gemini/skills"),
}


class SkillError(Exception):
    pass


def carried() -> str:
    return resources.files("chainhome_cli").joinpath("skill/SKILL.md").read_text("utf-8")


def installed_text() -> str:
    text = carried()
    return (text if text.endswith("\n") else text + "\n") + "\n" + MARK + "\n"


def target(folder: Path) -> Path:
    return folder.expanduser() / NAME / "SKILL.md"


def replace_file(path: Path, text: str) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise SkillError(f"{path} is a symbolic link; remove it or give another --dir")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".SKILL.", suffix=".md")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise


def install(folder: Path, force: bool = False) -> Path:
    path = target(folder)
    if path.exists() and not force:
        held = path.read_text("utf-8", errors="replace")
        if MARK not in held:
            raise SkillError(
                f"{path} exists and was not written by chainhome; give --force to replace it"
            )
    replace_file(path, installed_text())
    return path


def refresh(folders: dict[str, Path] | None = None) -> list[Path]:
    rewritten = []
    want = installed_text()
    for folder in (folders or FOLDERS).values():
        path = target(folder)
        try:
            if path.is_symlink():
                continue
            held = path.read_text("utf-8")
            if MARK in held and held != want:
                replace_file(path, want)
                rewritten.append(path)
        except (OSError, SkillError):
            continue
    return rewritten


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chainhome skill",
        description="Install the agent skill into an agent's skills folder, or print it. "
        "Claude Code, Codex and Gemini CLI can install it as a plugin or an extension instead.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True, metavar="{install,print}")
    install_verb = verbs.add_parser("install", help="write the skill into a skills folder")
    install_verb.add_argument(
        "agent",
        nargs="?",
        choices=sorted(FOLDERS),
        default="agents",
        help="agents (the default): ~/.agents/skills, read by Codex, Gemini CLI and OpenCode; "
        "claude: ~/.claude/skills; gemini: ~/.gemini/skills, read by Gemini CLI and "
        "Antigravity CLI",
    )
    install_verb.add_argument("--dir", help="write the skill under this folder instead")
    install_verb.add_argument(
        "--force",
        action="store_true",
        help="replace a SKILL.md that chainhome did not write",
    )
    verbs.add_parser("print", help="print the skill")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.verb == "print":
        sys.stdout.write(carried())
        return 0
    folder = Path(args.dir) if args.dir else FOLDERS[args.agent]
    try:
        path = install(folder, force=args.force)
    except SkillError as err:
        sys.stderr.write(f"error: {err}\n")
        return 1
    except OSError as err:
        sys.stderr.write(f"error: cannot write the skill under {folder}: {err.strerror or err}\n")
        return 1
    print(f"installed the chainhome skill at {path}")
    print("start a new agent session to load it; chainhome guide keeps it current")
    return 0
