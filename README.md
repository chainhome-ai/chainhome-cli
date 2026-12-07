# chainhome-cli

The command-line client for [Chain Home](https://chainhome.ai), and the agent skill that teaches an AI agent to use it. Chain Home keeps a record of ships, military aircraft, satellite navigation interference, satellite imagery, sea and wind conditions, undersea cables and pipelines, and seismic events around Europe. The client queries that record for a person whom Chain Home has invited and who has signed in.

Access is by invitation. You can request it at [chainhome.ai](https://chainhome.ai).

## Install

The client is installed with [uv](https://docs.astral.sh/uv/), which also installs a suitable Python if the machine has none. Nothing else is needed.

On macOS or Linux:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, in PowerShell:

```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new terminal so that the shell finds `uv`, then install the client and sign in:

```
uv tool install chainhome-cli --index https://cli.chainhome.ai/simple/
chainhome login
```

If the shell cannot find `chainhome` after the install, run `uv tool update-shell` and open a new terminal.

## Sign in

`chainhome login` prints a sign-in address and a code, opens the address in your browser, and waits while you sign in and confirm the code. Confirm a code only when you have just run `chainhome login` yourself: Chain Home never sends you a code to confirm.

The client keeps the session in your operating system's keyring: the Keychain on macOS, the Credential Manager on Windows, and the Secret Service from GNOME Keyring or KWallet on Linux. It refuses to keep the session in a plain file, so a machine with no keyring service cannot sign in. That includes most remote shells over SSH, WSL and containers.

`chainhome login` prints your account ID. If Chain Home refuses your queries after your first sign-in, your access has not been switched on yet: write to contact@chainhome.ai with that account ID. `chainhome logout` ends the session.

## Use

```
chainhome guide --out chainhome-guide.md
chainhome query "SELECT count() FROM chainhome.ship_positions WHERE observed_at >= now() - INTERVAL 1 HOUR"
chainhome query --recipe ship_static_history --param mmsi=352005218 --param since='2026-11-09 00:00:00' --param until='2026-11-10 00:00:00'
chainhome query --status
chainhome query --chip 55.95,12.70 --at 2026-11-09T06:00:00Z --out chip.png
```

Chain Home runs two services behind the client: the query store, which runs SQL over the record, and the application, which serves the guide, the status and the pictures. `chainhome guide` prints the guide that the application serves to signed-in users: the rules that prevent wrong answers, the tables and their columns, and the tested recipes. Read it before your first query. `chainhome query --help` lists every option.

## Give it to your AI agent

Install the client and sign in first. Then add the skill to your agent.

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

OpenCode, and any agent that reads `~/.agents/skills`:

```
chainhome skill install
```

Antigravity CLI, and any agent that reads `~/.gemini/skills`:

```
chainhome skill install gemini
```

## Updates

Chain Home updates the guide and the recipes itself, so most changes reach you with no action. Each time the guide is printed, and once a day before a query, the client asks Chain Home for the newest version of the client, and says so when one exists. To upgrade:

```
uv tool upgrade chainhome-cli
```

The skill changes rarely. A copy written by `chainhome skill install` is brought up to date the next time `chainhome guide` runs after an upgrade. Gemini CLI updates an extension installed with `--auto-update` by itself. Claude Code updates the plugin with `claude plugin update chainhome@chainhome`, or by itself once you turn on auto-update for the marketplace under `/plugin`. Codex refreshes its plugins with `codex plugin marketplace upgrade chainhome`.

## What the client sends, and where

- Your queries go to `https://chainhome.ai` with your session's access token, and Chain Home logs each query against your account.
- Signing in goes to Chain Home's sign-in provider at `https://chainhome.authkit.app`.
- The version check goes to `https://chainhome.ai`. Set `CHAINHOME_NO_UPDATE_CHECK=1` to turn it off.
- The client sends nothing anywhere else, collects no analytics, and keeps no token anywhere but the keyring. Chain Home's privacy notice is at [chainhome.ai/privacy](https://chainhome.ai/privacy).

## Licence

You may use, copy and change this client for your own use. You may not redistribute it or sell it. [LICENCE](LICENCE) gives the terms in full.

## Development

```
uv run --with pytest pytest
```

The tests start a local server in place of Chain Home and need no network.
