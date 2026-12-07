from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from chainhome_cli import __version__, command, skill

GUIDE_ROUTE = "api/cli/guide"
TABLE_ROUTE = "api/cli/guide/tables/{name}"
RECIPE_ROUTE = "api/cli/recipes/{name}"
VERSIONS_ROUTE = "api/cli"
TIMEOUT = 30.0
CHECK_TIMEOUT = 10.0
CHECK_EVERY_S = 24 * 3600
NO_CHECK_VARIABLE = "CHAINHOME_NO_UPDATE_CHECK"
UPGRADE = "uv tool upgrade chainhome-cli"

VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}")
UNPRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩]")


def application() -> str:
    return os.environ.get(command.APP_URL_VARIABLE) or command.DEFAULT_APP_URL


def cache_file() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "chainhome-cli" / "versions.json"


def version_tuple(text: object) -> tuple[int, ...] | None:
    if not isinstance(text, str) or not VERSION.fullmatch(text):
        return None
    return tuple(int(part) for part in text.split("."))


def read_cache() -> dict | None:
    try:
        held = json.loads(cache_file().read_text("utf-8"))
        checked = float(held["checked_at"])
    except (OSError, ValueError, TypeError, KeyError):
        return None
    age = time.time() - checked
    if not isinstance(held, dict) or not math.isfinite(checked) or not 0 <= age < CHECK_EVERY_S:
        return None
    return held


def write_cache(versions: dict) -> None:
    path = cache_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**versions, "checked_at": time.time()}), "utf-8")
    except OSError:
        pass


def fetch_versions() -> dict | None:
    try:
        body, _ = command.ask_application(application(), VERSIONS_ROUTE, None, CHECK_TIMEOUT)
        versions = json.loads(body.decode("utf-8"))
    except (command.QueryError, ValueError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(versions, dict):
        return None
    return {key: versions.get(key) for key in ("latest", "minimum")}


def too_old(versions: dict) -> bool:
    mine, minimum = version_tuple(__version__), version_tuple(versions.get("minimum"))
    return mine is not None and minimum is not None and mine < minimum


def check_version(daily: bool = False) -> int:
    if os.environ.get(NO_CHECK_VARIABLE):
        return 0
    versions = read_cache() if daily else None
    if versions is not None and too_old(versions):
        versions = None
    if versions is None:
        versions = fetch_versions()
        if versions is None:
            return 0
        write_cache(versions)
    if too_old(versions):
        command.say(
            f"error: Chain Home needs chainhome-cli {versions['minimum']} or later, and this is "
            f"{__version__}; upgrade with: {UPGRADE}",
            file=sys.stderr,
        )
        return 1
    mine, latest = version_tuple(__version__), version_tuple(versions.get("latest"))
    if mine is not None and latest is not None and mine < latest:
        command.say(
            f"note: chainhome-cli {versions['latest']} is available, and this is {__version__}; "
            f"upgrade with: {UPGRADE}",
            file=sys.stderr,
        )
    return 0


def printable(text: str) -> str:
    return UNPRINTABLE.sub("", text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chainhome guide",
        description="Print the guide Chain Home serves to signed-in users: the rules that "
        "prevent wrong answers, the tables and the recipes. Read it before the first query of "
        "a session.",
    )
    parser.add_argument(
        "kind",
        nargs="?",
        choices=("table", "recipe"),
        help="print one table's full column comments, or one recipe's SQL, instead",
    )
    parser.add_argument("name", nargs="?", help="the table's or the recipe's name")
    parser.add_argument(
        "--out",
        metavar="FILE",
        help="write the text to this file rather than the terminal",
    )
    return parser


def write_out(path: str, text: str) -> None:
    partial = path + ".partial"
    try:
        with open(partial, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(partial, path)
    except OSError as err:
        if os.path.exists(partial):
            os.remove(partial)
        raise command.QueryError(f"cannot write {path}: {err.strerror or err}") from None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.kind and not args.name:
        parser.error(f"give the {args.kind}'s name, as in chainhome guide {args.kind} NAME")
    if args.name and not args.kind:
        parser.error("say whether the name is a table or a recipe: chainhome guide table NAME")
    if args.kind == "table":
        route, what = TABLE_ROUTE.format(name=args.name), f"table {args.name}"
    elif args.kind == "recipe":
        route, what = RECIPE_ROUTE.format(name=args.name), f"recipe {args.name}"
    else:
        route, what = GUIDE_ROUTE, "guide"
    if not args.kind:
        refused = check_version()
        if refused:
            return refused
    try:
        if args.name and not command.RECIPE_NAME.fullmatch(args.name):
            raise command.QueryError(f"{args.name!r} is not the name of a {args.kind}")
        try:
            body, _ = command.ask_application(application(), route, None, TIMEOUT)
        except command.ApplicationRefusal as err:
            if err.status == 404 and not err.route_missing:
                raise command.QueryError(
                    f"the guide holds no {what}; chainhome guide lists the tables and recipes"
                ) from None
            raise
        text = printable(body.decode("utf-8"))
        if not text.endswith("\n"):
            text += "\n"
        if args.out:
            write_out(args.out, text)
    except command.QueryError as err:
        command.say(f"error: {err}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        command.say(f"error: the {what} Chain Home sent is not UTF-8 text", file=sys.stderr)
        return 1
    if args.out:
        command.say(f"wrote the {what} to {args.out} ({len(text.encode('utf-8')):,} bytes)")
    else:
        changed = command.degrade_unencodable(sys.stdout)
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except BrokenPipeError:
            return command.closed_pipe(sys.stdout)
        finally:
            if changed:
                try:
                    sys.stdout.reconfigure(errors="strict")
                except (AttributeError, ValueError, OSError):
                    pass
    if not args.kind:
        skill.refresh()
    return 0
