# chainhome-cli

The command-line client for [Chain Home](https://chainhome.ai), with a skill that lets an AI agent use it. Access is by invitation, which you can request at [chainhome.ai](https://chainhome.ai).

## Install

Install [uv](https://docs.astral.sh/uv/) first. On macOS or Linux:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, in PowerShell:

```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then open a new terminal and run:

```
uv tool install chainhome-cli --index https://cli.chainhome.ai/simple/
chainhome login
```

If the shell cannot find `chainhome`, run `uv tool update-shell` and open another terminal.

`chainhome login` opens a sign-in page in your browser and prints your account ID. If Chain Home refuses your queries after your first sign-in, send that ID to contact@chainhome.ai. Only confirm a sign-in code that you started yourself.

The client keeps your session in the system keyring, so it cannot sign in where there is none, as in most SSH sessions, WSL and containers.

## Use

```
chainhome guide --out chainhome-guide.md
chainhome query "SELECT count() FROM chainhome.ship_positions WHERE observed_at >= now() - INTERVAL 1 HOUR"
chainhome query --status
```

Read the guide before your first query. `chainhome query --help` lists every option.

## Add it to your agent

Claude Code:

```
claude plugin marketplace add chainhome-ai/chainhome-cli
claude plugin install chainhome@chainhome
```

Codex:

```
codex plugin marketplace add chainhome-ai/chainhome-cli
codex plugin add chainhome@chainhome
```

Gemini CLI:

```
gemini extensions install https://github.com/chainhome-ai/chainhome-cli --auto-update
```

OpenCode and other agents that read `~/.agents/skills`:

```
chainhome skill install
```

Antigravity CLI:

```
chainhome skill install gemini
```

## Updates

The client tells you when a new version is out. To upgrade it:

```
uv tool upgrade chainhome-cli
```

Chain Home updates the guide and the recipes on its side. Gemini CLI keeps the skill current by itself, and Claude Code and Codex update it when you update their plugins.

## Privacy

The client talks to `chainhome.ai` and to its sign-in provider, `chainhome.authkit.app`, and to nothing else. Chain Home logs your queries against your account. The client collects no analytics, and you can turn off its update check with `CHAINHOME_NO_UPDATE_CHECK=1`. The [privacy notice](https://chainhome.ai/privacy) has the details.

## Verify a release

Each wheel carries a build attestation, signed through Sigstore, that names the workflow and the commit that built it. To check one, download the wheel listed at https://cli.chainhome.ai/simple/chainhome-cli/ and run:

```
gh attestation verify chainhome_cli-0.1.1-py3-none-any.whl -R chainhome-ai/chainhome-cli
```

## Licence

You may use, copy and change the client for your own use, but you may not redistribute or sell it. [LICENCE](LICENCE) has the full terms.

## Development

Run the tests with `uv run --with pytest pytest`. They need no network.
