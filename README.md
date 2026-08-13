# csi-vault-client

**`ssh-agent`, but for `ansible-vault` passwords.**

Enter your Ansible vault passwords **once per session**, keep them **only in
memory**, and let playbooks decrypt with no GUI prompt and no plaintext vault
password file in your home directory. Works identically on Linux, macOS, and
inside an Ubuntu devcontainer.

```text
  mise run vault           ──prompt once──▶  ┌─────────────────────┐
  (per session)                              │   vault-agent       │  passwords
                                             │   (background,      │  live only
  ansible-playbook ...                       │    RAM only)        │  in here
        │                                    └─────────▲───────────┘
        │ needs vault-id 'prod'                        │ unix socket (0700 dir)
        ▼                                              │
  vault-client.py --vault-id prod ──────────asks───────┘
        │
        ▼ prints the password on stdout
  Ansible decrypts
```

## Contents

- [csi-vault-client](#csi-vault-client)
    - [Contents](#contents)
    - [Why this exists](#why-this-exists)
    - [How it works](#how-it-works)
    - [The two entry-point scripts](#the-two-entry-point-scripts)
        - [`vault-agent.py`](#vault-agentpy)
        - [`vault-client.py`](#vault-clientpy)
    - [Repository layout](#repository-layout)
    - [Using it in an Ansible project (git subtree)](#using-it-in-an-ansible-project-git-subtree)
        - [1. Vendor it](#1-vendor-it)
        - [2. Wire up mise](#2-wire-up-mise)
        - [3. Daily use](#3-daily-use)
        - [Updating the vendored copy](#updating-the-vendored-copy)
    - [Runtime compatibility](#runtime-compatibility)
    - [Security notes](#security-notes)
    - [AWX and CI](#awx-and-ci)
    - [Developing this repository](#developing-this-repository)
    - [Tests](#tests)
    - [Troubleshooting](#troubleshooting)
    - [Editor extensions and the mise environment](#editor-extensions-and-the-mise-environment)

## Why this exists

The usual way to hand Ansible a vault-id password is a plaintext file in your
home directory referenced from `vault_identity_list` — a long-lived secret on
every developer's disk, copied into every devcontainer. This keeps the
passwords **in memory only**, `ssh-agent` style:

- **Nothing on disk** — secrets live in the agent process and vanish on logout,
  container teardown, TTL expiry, or `vault:clear`.
- **Multiple vault identities** are first-class — one prompt per vault-id, one
  shared agent.
- **Same behavior on Linux, macOS, and in a devcontainer** — a terminal prompt
  and a Unix socket, with no GUI, keyring, or third-party dependencies.
- **AWX is untouched** — see [AWX and CI](#awx-and-ci).

## How it works

- Ansible treats any executable whose basename ends in `-client.py` as a vault
  **client script** and calls it as `vault-client.py --vault-id <label>`, using
  whatever it prints on stdout as that identity's password.
- `vault-client.py` resolves the password in order:
    1. `$VAULT_PW_<LABEL>` — an environment escape hatch for CI / one-off
       overrides (label upper-cased, non-alphanumerics become `_`, so `prod-db`
       maps to `$VAULT_PW_PROD_DB`).
    2. the running in-memory **vault agent**, over its per-user Unix socket.

  If neither resolves, it exits non-zero with a hint, so Ansible fails loudly
  instead of hanging on a prompt mid-run.
- `vault-agent.py start` prompts once per identity, then double-forks into a
  detached daemon that holds the secrets in a plain dict in RAM and serves them
  over the socket until it receives `SIGTERM` (`vault:clear`), its optional
  `--ttl` elapses, or the session / container ends.

The agent and client speak a tiny newline-delimited JSON protocol over the
socket. The socket lives in a per-user `0700` directory (that directory is the
primary access control, exactly as `ssh-agent` does it); the socket itself is
`0600`, with a peer-UID check on Linux as defence in depth.

## The two entry-point scripts

Both scripts live at the repository root and are **thin launchers**: they add
the sibling `src/` directory to `sys.path` and delegate to the
`csi_vault_client` package, so they run with **zero install** (important for the
vendored / devcontainer case). All real logic lives in
[`src/csi_vault_client/`](src/csi_vault_client).

### `vault-agent.py`

The in-memory agent and its CLI. This is what `mise run vault` invokes.

```bash
vault-agent.py start [LABELS...] [--ttl MIN] [--reprompt]
vault-agent.py status
vault-agent.py stop
```

- `start` — prompt once for each identity (from `$ANSIBLE_VAULT_IDENTITY_LIST`,
  or the labels you pass), then detach into the background daemon. Re-running
  `start` stops any existing agent and re-primes fresh.
    - `--ttl MIN` — forget everything and exit after `MIN` minutes. **Defaults
      to 8 hours** so secrets never sit in RAM indefinitely; pass `--ttl 0` to
      disable expiry.
    - `--reprompt` — type each password twice to catch typos.
- `status` — show whether the agent is running and which identities it holds.
- `stop` — shut the agent down and wipe its memory.

### `vault-client.py`

The Ansible vault-id client script. **Ansible** runs this, once per identity;
you normally never call it by hand. It prints the resolved password on stdout
(no trailing newline) and exits `0`, or exits `1` with a hint if the password
can't be resolved.

## Repository layout

```text
csi-vault-client-python/
├── vault-agent.py            # entry-point shim (agent CLI)
├── vault-client.py           # entry-point shim (Ansible client script)
├── src/csi_vault_client/
│   ├── paths.py              # per-user runtime dir / socket path selection
│   ├── protocol.py           # newline-delimited JSON wire protocol
│   ├── agent.py              # the daemon + start/status/stop CLI
│   └── client.py             # vault-id resolution (env override, then agent)
├── tests/                    # pytest suite (unit + protocol + forked e2e)
├── pyproject.toml            # package metadata, ruff/mypy/pytest/bandit config
├── .mise.toml                # pinned toolchain (python, uv, just)
└── justfile                  # dev task runner (just check, just test, ...)
```

The path-selection logic used to be copy-pasted between the two scripts (and had
to stay byte-for-byte in sync, or agent and client would look for the socket in
different places). It now lives once in `paths.py` and both import it.

When the package is **pip-installed** instead of vendored, `[project.scripts]`
exposes `vault-agent` and `vault-client` console commands. The Ansible client
contract still needs a file named `*-client.py` on disk, so vendored use relies
on the root `vault-client.py`, not the console script.

## Using it in an Ansible project (git subtree)

Vendor this repo into each Ansible project with `git subtree`. Unlike a
submodule, the files are physically present after a normal clone — nothing to
`--recurse-submodules`, nothing that breaks a devcontainer rebuild — and
updates arrive through an ordinary `git pull`.

### 1. Vendor it

From the **consumer** Ansible repo's root (replace the URL with the real
remote):

```bash
git subtree add --prefix=vault-tooling https://github.com/ohioit/csi-vault-client-python.git main --squash
```

You now have a `vault-tooling/` directory containing `vault-client.py`,
`vault-agent.py`, and their `src/`.

**Recommended: pin to a released tag** instead of tracking `main`, so vendored
code only changes when you deliberately bump it. Any tag or commit SHA works in
place of the branch name — `git subtree` fetches that exact ref from the URL for
you (no separate `git fetch --tags` needed):

```bash
git subtree add --prefix=vault-tooling https://github.com/ohioit/csi-vault-client-python.git v.1.0 --squash
```

### 2. Wire up mise

Add this to the consumer repo's `.mise.toml`. Keep the identity list in mise
`[env]` (**not** in a committed `ansible.cfg`) so it only exists inside a
developer's mise-activated shell — AWX never sees it.

```toml
[env]
# One entry per vault-id your project uses. Points Ansible at the vendored
# client script; visible only inside a mise-activated shell.
ANSIBLE_VAULT_IDENTITY_LIST = "dev@{{config_root}}/vault-tooling/vault-client.py,prod@{{config_root}}/vault-tooling/vault-client.py"
# Only try the secret whose id matches the encrypted data's id.
ANSIBLE_VAULT_ID_MATCH = true

# The path is double-quoted so it survives a checkout dir with spaces
# (e.g. `/home/you/git repo/...`); mise runs `run` through a shell, which
# would otherwise word-split on the space. Single-quoted TOML keeps the
# inner quotes literal while `{{config_root}}` still expands.
[tasks.vault]
description = "Prompt for each vault identity and cache it in memory for this session"
run = 'python "{{config_root}}/vault-tooling/vault-agent.py" start'

[tasks."vault:status"]
description = "Show which vault identities are currently cached"
run = 'python "{{config_root}}/vault-tooling/vault-agent.py" status'

[tasks."vault:clear"]
description = "Wipe cached vault passwords from memory"
run = 'python "{{config_root}}/vault-tooling/vault-agent.py" stop'
```

### 3. Daily use

```bash
mise run vault            # prompts once per identity, caches in memory
ansible-playbook site.yml # ...decrypts silently for the rest of the session

mise run vault:status     # what's cached right now?
mise run vault:clear      # wipe it (e.g. before stepping away)
```

Cached passwords expire **8 hours** after you prime them by default, so a
forgotten session doesn't keep them in RAM overnight. Options are passed through
after `--`:

```bash
mise run vault -- --ttl 60   # override: auto-forget after 60 minutes
mise run vault -- --ttl 0    # override: never expire (until logout / clear)
mise run vault -- dev        # prime only the 'dev' identity
mise run vault -- --reprompt # type each password twice to catch typos
```

In a **devcontainer**, prime once per container session. The agent runs inside
the container, so every terminal you open (`docker exec`, extra VS Code
terminals) shares the cached passwords. When the container stops or is rebuilt,
the process dies and the secrets are gone — re-run `mise run vault`.

> **One agent per user, per host.** The cache is keyed only by user id, with no
> project component, and `start` fully replaces it. Priming a second project on
> the same machine re-primes the single shared agent; if two projects use the
> same label name for different passwords, the last prime wins. Prime the
> project you're about to run.

### Updating the vendored copy

Only the maintainer doing the update runs this; teammates just `git pull`:

```bash
git subtree pull --prefix=vault-tooling https://github.com/ohioit/csi-vault-client-python.git main --squash
# or, if you pinned to a tag, bump to the new one:
git subtree pull --prefix=vault-tooling https://github.com/ohioit/csi-vault-client-python.git v0.1.1 --squash
```

This lands as a normal, reviewable commit in the consumer repo's history.
Integrate that branch into `main` with a **merge** or **squash-merge**, never a
rebase: `git subtree` writes a merge commit, and rebasing a branch that contains
one replays unrelated history and spawns spurious conflicts on files you never
touched.

## Runtime compatibility

- **Development and CI** for this repository run on **Python 3.14** (see
  [`.mise.toml`](.mise.toml) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml)),
  which is what `requires-python` in [`pyproject.toml`](pyproject.toml)
  advertises for pip-installing the package.
- **The vendored scripts run under whatever `python` Ansible invokes** — which
  in a devcontainer may be older than 3.14. The runtime code is therefore
  written to be compatible back to **Python 3.9** (it uses
  `from __future__ import annotations` and avoids syntax newer than 3.9 at
  runtime), and depends only on the standard library.

## Security notes

- **Nothing is written to disk.** The only file on disk is the socket, inside a
  `0700` per-user directory (`$XDG_RUNTIME_DIR/...` on Linux, `$TMPDIR/...` on
  macOS). The socket itself is `0600`.
- **Other local users are blocked** by the `0700` directory, plus a peer-UID
  check on the socket on Linux (`SO_PEERCRED`).
- **Time-boxed by default.** Secrets expire 8 hours after priming, so a
  forgotten session doesn't hold them indefinitely. Shorten it with `--ttl MIN`
  on shared boxes, or disable it with `--ttl 0`.
- **Honest caveat:** against an attacker who *already runs as your UID*, this is
  no stronger than any other approach — they could read the agent's memory or
  `ptrace` your `ansible-playbook` process. The value here is **zero disk
  footprint**, **session scoping**, and the **TTL cap**, not resistance to a
  same-user compromise.

## AWX and CI

- **AWX**: untouched. AWX injects vault credentials through its own mechanism
  and does not run mise, so it never sees `ANSIBLE_VAULT_IDENTITY_LIST` and
  never calls these scripts. Keep the identity list out of any `ansible.cfg`
  that AWX consumes.
- **CI (e.g. GitHub Actions), if you add it later**: set `VAULT_PW_<LABEL>`
  environment variables from your CI secret store (label upper-cased,
  non-alphanumerics become `_`; e.g. `prod-db` → `VAULT_PW_PROD_DB`).
  `vault-client.py` prefers that over the agent, so non-interactive runs work
  with no agent and no code changes.

## Developing this repository

This repo follows the team's Python template: [mise](https://mise.jdx.dev/) pins
the toolchain, [uv](https://docs.astral.sh/uv/) manages dependencies, and
[just](https://just.systems/) runs tasks.

```bash
mise trust        # trust this repo's mise config (once per machine)
mise install      # install pinned python, uv, just
just init         # create the venv and install dev dependencies (uv sync)
just check        # run the full quality gate
```

| Command | Description |
| --- | --- |
| `just fmt` | Format code with Ruff |
| `just lint` | Lint and format-check with Ruff |
| `just typecheck` | Static type-check with mypy (strict) |
| `just test` | Run the pytest suite with coverage |
| `just security` | Run bandit and pip-audit |
| `just check` | Full local quality gate (lint, typecheck, test, security) |
| `just check-no-test` | Quality gate without pytest |

**Where to edit:** put logic in `src/csi_vault_client/`. The root
`vault-agent.py` / `vault-client.py` are deliberately thin launchers — keep them
that way so the zero-install path stays trivial. After any change, run
`just check`.

## Tests

The suite lives in [`tests/`](tests) and mirrors the package:

- `test_paths.py` — runtime dir / socket path selection, including the AF_UNIX
  length-limit fallback.
- `test_protocol.py` — the JSON wire protocol, exercised over real sockets.
- `test_client.py` — env-override resolution, agent-lookup failures, and the
  client CLI's exit codes.
- `test_agent.py` — label parsing, prompting (with `getpass` patched), peer
  authorization, request handling over an in-process socketpair, the accept
  loop and TTL expiry, lifecycle helpers, every subcommand, and a **full
  end-to-end test** (`test_start_daemon_end_to_end`) that forks a real daemon,
  fetches a password back through the client over the socket, and stops it.
- `test_entrypoints.py` — the `python -m` guards and the root `vault-agent.py`
  / `vault-client.py` launchers, so the zero-install path is covered too.

**Isolation.** [`tests/conftest.py`](tests/conftest.py) has an autouse fixture
that points `XDG_RUNTIME_DIR` at a short, private, throwaway directory for every
test. This matters for two reasons: pytest's `tmp_path` is too long to host an
AF_UNIX socket under the length cap, and without isolation a test could bind the
*real* per-user socket and disturb a developer's actual running agent.

**Daemon paths without a daemon.** `_serve`, `_daemonize_and_serve` and
`_shutdown` either end in `os._exit` or block forever by design, so they can't
be called straight from a test. `test_agent.py` drives them in-process with a
catchable `ProcessExit` stand-in for `os._exit`, a scripted listening socket,
and a fake clock — the accept loop, the double fork, TTL expiry and the
bind-failure path are all asserted without forking or waiting on wall-clock
time.

Run them:

```bash
just test                                   # whole suite + coverage (via just)
uv run pytest                               # whole suite (verbose by default)
uv run pytest -q                            # whole suite, quiet
uv run pytest tests/test_agent.py           # one file
uv run pytest -k end_to_end                 # just the forked-daemon e2e test
uv run pytest --no-cov                      # skip the coverage report
```

Runs are verbose (one line per test) and end with a short **Sample
Confirmations** block: five curated one-liners naming what the run actually
proved, collected through the `sample_confirmations` fixture in
[`tests/conftest.py`](tests/conftest.py).

The end-to-end test needs `os.fork` and a Unix socket, so it is automatically
**skipped on platforms without `fork()`** (native Windows; use WSL). Its daemon
work happens in a forked child, whose lines never reach the parent's coverage
numbers — the in-process daemon tests above cover them instead. Coverage of
`src/` is **100%**, gated at 90% (`--cov-fail-under=90`), so a regression that
drops whole modules fails the run.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `no vault agent is running for vault-id 'x'` | Run `mise run vault`. |
| `no password cached for vault-id 'x'` | That label wasn't primed — check `ANSIBLE_VAULT_IDENTITY_LIST`, re-run `mise run vault`. |
| `ANSIBLE_VAULT_IDENTITY_LIST is not set` | You're not in the mise env: `mise trust` / `mise install`, or pass labels: `mise run vault -- dev prod`. |
| Prompt doesn't appear | You need a terminal (TTY). Don't run `mise run vault` from a non-interactive context. |
| Wrong password after switching projects | The shared agent was re-primed by another project; run `mise run vault` in this one. |
| Want a clean slate | `mise run vault:clear`, then `mise run vault`. |
| `no valid ansible vault config found` when en/decrypting from your editor | The editor extension runs outside your mise env — see [Editor extensions and the mise environment](#editor-extensions-and-the-mise-environment). |
| `python: can't open file '.../git'` (path truncated at a space) | Your checkout path has a space and the mise task isn't quoted. Wrap the script path in double quotes: `run = 'python "{{config_root}}/vault-tooling/vault-agent.py" start'`. |

## Editor extensions and the mise environment

`ANSIBLE_VAULT_IDENTITY_LIST` lives in mise `[env]`, which is **directory-scoped**
— it reaches interactive shells and `mise run`, but **not** the VS Code
extension-host process. So a VS Code Ansible Vault extension (or any
editor-driven en/decrypt) can fail with **"no valid ansible vault config found"**
even when your terminal has the variable, `mise run vault` works, and the agent
is running. The CLI works because your shell is mise-activated; the extension is
a separate process that isn't — especially when the editor was launched from the
GUI (Dock / Launchpad / GNOME app drawer), where it inherits the login
environment and never went through mise.

The fix is always the same idea: **the `ansible-vault` process the editor spawns
has to inherit the mise env.** Pick whichever route fits — you only do this once
per machine, not per repo:

- **Install the mise VS Code extension** (`hverlin.mise-vscode`) — *recommended
  for local machines.* It reads the workspace's `.mise.toml`, resolves the
  `[env]` block, and hands those variables to the tooling other extensions run.
  Works for every repo regardless of how VS Code was launched, with no per-repo
  configuration.
- **Devcontainers:** add the variable to `devcontainer.json` `remoteEnv` with an
  absolute path (mise's `{{config_root}}` does not expand here — use
  `${containerWorkspaceFolder}`):

  ```jsonc
  "remoteEnv": {
    "ANSIBLE_VAULT_IDENTITY_LIST": "dev@${containerWorkspaceFolder}/vault-tooling/vault-client.py,prod@${containerWorkspaceFolder}/vault-tooling/vault-client.py"
  }
  ```

- **Or launch VS Code from the project directory.** From a terminal, `cd` into
  the consumer repo — so mise activates and the uv venv plus `[env]` are present
  — then run `code .`. The new window's extension host inherits that
  environment, so `ansible-vault` sees the identity list. On macOS, fully quit
  VS Code first (Cmd+Q): `code .` into an already-running instance just reuses
  the old, mise-less process.
- **Or just use the terminal.** Run `ansible-vault ...` (or a `mise run` task)
  from your mise-activated shell, where the identity list is already present.

These help only if the extension shells out to the real `ansible-vault` and
supports client-script identity lists; extensions that require a plain
`vault_password_file` in `ansible.cfg` can't use them (keep those on the
terminal).
