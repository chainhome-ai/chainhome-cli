from __future__ import annotations

import sys

from chainhome_cli import __version__, command, guide, skill

USAGE = """\
usage: chainhome COMMAND [OPTIONS]

Query Chain Home's record of ships, military aircraft, satellite navigation
interference, satellite imagery, sea and wind conditions, undersea cables and
pipelines, and seismic events around Europe, once you have been invited and
have signed in.

commands:
  login      sign in to Chain Home in a browser and keep the session in the keyring
  logout     end the session
  query      run SQL or a recipe, or ask for the status, a picture or raw values
  guide      print the guide: the rules, the tables and the recipes
  skill      install the agent skill into an agent's skills folder
  version    print this client's version

Run chainhome COMMAND --help for a command's options.
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0
    verb, rest = args[0], args[1:]
    if verb in ("version", "--version", "-V"):
        print(f"chainhome-cli {__version__}")
        return 0
    if verb in ("login", "logout"):
        return command.main(rest, prog=f"chainhome {verb}", verb=verb)
    if verb == "query":
        if not {"-h", "--help", "--app-url", "--url"} & {arg.split("=")[0] for arg in rest}:
            refused = guide.check_version(daily=True)
            if refused:
                return refused
        return command.main(rest, prog="chainhome query")
    if verb == "guide":
        return guide.main(rest)
    if verb == "skill":
        return skill.main(rest)
    sys.stderr.write(f"chainhome: there is no command {verb!r}\n\n{USAGE}")
    return 2
