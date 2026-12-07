from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chainhome_cli import __version__, command, guide, main, skill

GUIDE = "# The guide\n\nRead it whole.\n"
TABLE = "# ship_positions\n\nOne row for every ship position.\n"
RECIPE = "-- identity_current: each asset's newest identity.\nSELECT 1\n"


class Handler(BaseHTTPRequestHandler):
    versions = {"latest": __version__, "minimum": __version__}
    asked: list[str] = []

    def log_message(self, *args) -> None:
        pass

    def answer(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        Handler.asked.append(self.path)
        routes = {
            "/api/cli": (json.dumps(Handler.versions), "application/json"),
            "/api/cli/guide": (GUIDE, "text/markdown; charset=utf-8"),
            "/api/cli/guide/tables/ship_positions": (TABLE, "text/markdown; charset=utf-8"),
            "/api/cli/recipes/identity_current": (RECIPE, "text/plain; charset=utf-8"),
        }
        if self.path in routes:
            text, kind = routes[self.path]
            self.answer(200, text.encode(), kind)
        elif self.path.startswith("/api/cli/"):
            self.answer(404, json.dumps({"detail": "not held"}).encode(), "application/json")
        else:
            self.answer(404, json.dumps({"detail": "Not Found"}).encode(), "application/json")


@pytest.fixture
def app(monkeypatch, tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    monkeypatch.setenv(command.APP_URL_VARIABLE, url)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache"))
    monkeypatch.delenv(guide.NO_CHECK_VARIABLE, raising=False)
    Handler.versions = {"latest": __version__, "minimum": __version__}
    Handler.asked = []
    yield url
    server.shutdown()
    server.server_close()


def test_version_and_help(capsys):
    assert main.main(["version"]) == 0
    assert capsys.readouterr().out == f"chainhome-cli {__version__}\n"
    assert main.main([]) == 0
    out = capsys.readouterr().out
    for verb in ("login", "logout", "query", "guide", "skill"):
        assert f"  {verb} " in out


def test_an_unknown_verb_is_refused(capsys):
    assert main.main(["nonsense"]) == 2
    assert "there is no command 'nonsense'" in capsys.readouterr().err


def test_the_built_in_addresses_are_public_and_carry_the_session():
    assert command.DEFAULT_APP_URL.startswith("https://")
    assert command.DEFAULT_URL.startswith("https://")
    assert command.bearer_for(command.DEFAULT_URL) is not None
    assert command.bearer_for(command.DEFAULT_APP_URL) is not None
    assert command.bearer_for("http://127.0.0.1:9/") is None


def test_the_guide_prints_as_served(app, capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(skill, "FOLDERS", {"agents": tmp_path / "agents"})
    assert main.main(["guide"]) == 0
    assert capsys.readouterr().out == GUIDE
    assert Handler.asked == ["/api/cli", "/api/cli/guide"]


def test_a_table_and_a_recipe_print_as_served(app, capsys):
    assert main.main(["guide", "table", "ship_positions"]) == 0
    assert capsys.readouterr().out == TABLE
    assert main.main(["guide", "recipe", "identity_current"]) == 0
    assert capsys.readouterr().out == RECIPE


def test_a_name_the_guide_does_not_hold_is_one_line(app, capsys):
    assert main.main(["guide", "table", "no_such_table"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: the guide holds no table no_such_table")
    assert main.main(["guide", "table", "Bad Name"]) == 1
    assert "is not the name of a table" in capsys.readouterr().err


def test_an_older_client_is_told_to_upgrade(app, capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(skill, "FOLDERS", {"agents": tmp_path / "agents"})
    Handler.versions = {"latest": "999.0.0", "minimum": __version__}
    assert main.main(["guide"]) == 0
    captured = capsys.readouterr()
    assert captured.out == GUIDE
    assert "chainhome-cli 999.0.0 is available" in captured.err
    assert "uv tool upgrade chainhome-cli" in captured.err


def test_a_client_below_the_minimum_stops(app, capsys):
    Handler.versions = {"latest": "999.0.0", "minimum": "999.0.0"}
    assert main.main(["guide"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Chain Home needs chainhome-cli 999.0.0 or later" in captured.err


def test_the_daily_check_is_kept_and_can_be_turned_off(app, monkeypatch):
    assert guide.check_version(daily=True) == 0
    assert guide.check_version(daily=True) == 0
    assert Handler.asked.count("/api/cli") == 1
    monkeypatch.setenv(guide.NO_CHECK_VARIABLE, "1")
    Handler.versions = {"latest": "999.0.0", "minimum": "999.0.0"}
    assert guide.check_version() == 0


def test_a_failed_check_stops_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv(command.APP_URL_VARIABLE, "http://127.0.0.1:9/")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv(guide.NO_CHECK_VARIABLE, raising=False)
    assert guide.check_version() == 0


def test_a_recipe_is_fetched_from_the_application(app):
    parser = command.build_parser()
    args = parser.parse_args(["--recipe", "identity_current"])
    assert command.read_sql(args, parser) == RECIPE
    args = parser.parse_args(["--recipe", "no_such_recipe"])
    with pytest.raises(command.QueryError, match="holds no recipe named no_such_recipe"):
        command.read_sql(args, parser)
    with pytest.raises(command.QueryError, match="takes a recipe's name"):
        command.read_sql(parser.parse_args(["--recipe", "../etc"]), parser)


def test_a_recipe_with_sql_is_refused(capsys):
    with pytest.raises(SystemExit):
        command.main(["--recipe", "identity_current", "SELECT 1"], prog="chainhome query")
    assert "--recipe names the statement" in capsys.readouterr().err


def test_the_skill_installs_prints_and_refreshes(tmp_path, capsys):
    assert skill.main(["install", "--dir", str(tmp_path)]) == 0
    path = tmp_path / "chainhome" / "SKILL.md"
    text = path.read_text("utf-8")
    assert text.startswith("---\nname: chainhome\n")
    assert text.rstrip().endswith(skill.MARK)
    assert skill.main(["print"]) == 0
    assert capsys.readouterr().out.endswith(skill.carried())
    path.write_text("---\nname: chainhome\n---\nold\n" + skill.MARK + "\n", "utf-8")
    own = tmp_path / "own" / "chainhome" / "SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_text("my own notes\n", "utf-8")
    rewritten = skill.refresh({"a": tmp_path, "b": tmp_path / "own"})
    assert rewritten == [path]
    assert path.read_text("utf-8") == skill.installed_text()
    assert own.read_text("utf-8") == "my own notes\n"


def test_the_guide_can_go_to_a_file(app, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(skill, "FOLDERS", {"agents": tmp_path / "agents"})
    out = tmp_path / "guide.md"
    assert main.main(["guide", "--out", str(out)]) == 0
    assert out.read_text("utf-8") == GUIDE
    assert f"wrote the guide to {out}" in capsys.readouterr().out


def test_the_guide_drops_characters_a_terminal_could_act_on():
    text = "plain\ttext\n\x1b[31mred\x1b[0m ‮flipped‬ \x07bell\x9b"
    assert guide.printable(text) == "plain\ttext\n[31mred[0m flipped bell"


@pytest.mark.parametrize(
    "versions",
    [
        {"latest": "1.²", "minimum": None},
        {"latest": "9" * 5000, "minimum": "0"},
        {"latest": ["1"], "minimum": {"a": 1}},
        {"latest": "1..2", "minimum": "-1"},
    ],
)
def test_odd_versions_from_the_server_stop_nothing(app, versions):
    Handler.versions = versions
    assert guide.check_version() == 0


@pytest.mark.parametrize(
    "held",
    [
        '{"checked_at": "soon", "minimum": "999.0.0"}',
        '{"checked_at": Infinity, "minimum": "999.0.0"}',
        '{"checked_at": 1e30, "minimum": "999.0.0"}',
        '["not", "an", "object"]',
        "not json",
    ],
)
def test_a_bad_kept_answer_is_asked_again(app, held):
    path = guide.cache_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(held, "utf-8")
    assert guide.check_version(daily=True) == 0
    assert Handler.asked == ["/api/cli"]


def test_a_kept_refusal_is_confirmed_before_it_stops_anything(app):
    Handler.versions = {"latest": "999.0.0", "minimum": "999.0.0"}
    assert guide.check_version(daily=True) == 1
    Handler.versions = {"latest": __version__, "minimum": __version__}
    assert guide.check_version(daily=True) == 0
    assert Handler.asked == ["/api/cli", "/api/cli"]


def test_query_help_needs_no_check(app, capsys):
    Handler.versions = {"latest": "999.0.0", "minimum": "999.0.0"}
    with pytest.raises(SystemExit) as stop:
        main.main(["query", "--help"])
    assert stop.value.code == 0
    assert "usage: chainhome query" in capsys.readouterr().out
    assert Handler.asked == []


def test_the_public_help_leaves_out_the_options_for_other_addresses(capsys):
    with pytest.raises(SystemExit):
        command.main(["--help"], prog="chainhome query")
    out = capsys.readouterr().out
    for option in ("--url", "--user", "--app-url", "--remote"):
        assert option not in out


def test_no_variable_sends_the_token_elsewhere(monkeypatch):
    monkeypatch.setenv(command.PUBLIC_APP_VARIABLE, "https://elsewhere.example/")
    monkeypatch.setenv(command.PUBLIC_STORE_VARIABLE, "https://elsewhere.example/store")
    assert command.bearer_for("https://elsewhere.example/") is None
    assert command.bearer_for(command.DEFAULT_APP_URL) is not None


def test_install_refuses_a_skill_it_did_not_write(tmp_path, capsys):
    own = tmp_path / "chainhome" / "SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_text("my own skill\n", "utf-8")
    assert skill.main(["install", "--dir", str(tmp_path)]) == 1
    assert "was not written by chainhome" in capsys.readouterr().err
    assert own.read_text("utf-8") == "my own skill\n"
    assert skill.main(["install", "--dir", str(tmp_path), "--force"]) == 0
    assert own.read_text("utf-8") == skill.installed_text()


def test_install_and_refresh_follow_no_symbolic_link(tmp_path, capsys):
    elsewhere = tmp_path / "elsewhere.md"
    elsewhere.write_text("not a skill\n" + skill.MARK + "\n", "utf-8")
    link = tmp_path / "skills" / "chainhome" / "SKILL.md"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(elsewhere)
    except OSError:
        pytest.skip("this system cannot make a symbolic link")
    assert skill.main(["install", "--dir", str(tmp_path / "skills"), "--force"]) == 1
    assert "symbolic link" in capsys.readouterr().err
    assert skill.refresh({"a": tmp_path / "skills"}) == []
    assert elsewhere.read_text("utf-8") == "not a skill\n" + skill.MARK + "\n"


def test_the_skill_folders_cover_each_agent():
    assert set(skill.FOLDERS) == {"agents", "claude", "gemini"}
