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
  vault-client.pyz --vault-id prod ─────────asks───────┘
        │
        ▼ prints the password on stdout
  Ansible decrypts
```

## Contents

- [csi-vault-client](#csi-vault-client)
    - [Contents](#contents)
    - [Why this exists](#why-this-exists)
    - [How it works](#how-it-works)
    - [The `vault-client.pyz` command](#the-vault-clientpyz-command)
    - [Repository layout](#repository-layout)
    - [Using it in an Ansible project (mise)](#using-it-in-an-ansible-project-mise)
        - [1. Wire up mise](#1-wire-up-mise)
        - [2. Authenticate to GitHub](#2-authenticate-to-github)
        - [3. Daily use](#3-daily-use)
        - [Updating to a new version](#updating-to-a-new-version)
        - [Migrating from git subtree](#migrating-from-git-subtree)
    - [Runtime compatibility](#runtime-compatibility)
    - [Security notes](#security-notes)
    - [AWX and CI](#awx-and-ci)
    - [Developing this repository](#developing-this-repository)
    - [CI](#ci)
    - [Releasing](#releasing)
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

- Ansible treats any executable whose name ends in `-client`, before any
  extension, as a vault **client script** and calls it as
  `vault-client.pyz --vault-id <label>`, using whatever it prints on stdout as
  that identity's password.
- As the client, `vault-client.pyz` resolves the password in order:
    1. `$VAULT_PW_<LABEL>` — an environment escape hatch for CI / one-off
       overrides (label upper-cased, non-alphanumerics become `_`, so `prod-db`
       maps to `$VAULT_PW_PROD_DB`).
    2. the running in-memory **vault agent**, over its per-user Unix socket.

  If neither resolves, it exits non-zero with a hint, so Ansible fails loudly
  instead of hanging on a prompt mid-run.
- `vault-client.pyz start` prompts once per identity, then double-forks into a
  detached daemon that holds the secrets in a plain dict in RAM and serves them
  over the socket until it receives `SIGTERM` (`vault:clear`), its optional
  `--ttl` elapses, or the session / container ends.

The agent and client speak a tiny newline-delimited JSON protocol over the
socket. The socket lives in a per-user `0700` directory (that directory is the
primary access control, exactly as `ssh-agent` does it); the socket itself is
`0600`, with a peer-UID check on Linux as defence in depth.

## The `vault-client.pyz` command

Everything ships as one executable file, `vault-client.pyz`: a Python
[zipapp](https://docs.python.org/3/library/zipapp.html) of the
[`csi_vault_client`](src/csi_vault_client) package. It needs only a `python3` on
`PATH`. The first argument picks the role:

```bash
vault-client.pyz start [LABELS...] [--ttl MIN] [--reprompt]
vault-client.pyz status
vault-client.pyz stop
vault-client.pyz [--vault-id LABEL]
```

- `start` — prompt once for each identity (from `$ANSIBLE_VAULT_IDENTITY_LIST`,
  or the labels you pass), then detach into the background daemon. Re-running
  `start` stops any existing agent and re-primes fresh.
    - `--ttl MIN` — forget everything and exit after `MIN` minutes. **Defaults
      to 4 hours** so secrets never sit in RAM indefinitely; pass `--ttl 0` to
      disable expiry.
    - `--reprompt` — type each password twice to catch typos.
- `status` — show whether the agent is running and which identities it holds.
- `stop` — shut the agent down and wipe its memory.
- `--vault-id LABEL` — the client role. **Ansible** runs this, once per
  identity; you normally never call it by hand. It prints the resolved password
  on stdout (no trailing newline) and exits `0`, or exits `1` with a hint if the
  password can't be resolved.

Any other command is rejected with exit code `2`, so a typo can't fall through
to the client and print a password to your terminal.

## Repository layout

```text
csi-vault-client-python/
├── src/csi_vault_client/
│   ├── cli.py                # the single command line; picks agent or client
│   ├── paths.py              # per-user runtime dir / socket path selection
│   ├── protocol.py           # newline-delimited JSON wire protocol
│   ├── agent.py              # the daemon + start/status/stop commands
│   └── client.py             # vault-id resolution (env override, then agent)
├── scripts/build_zipapp.py   # builds dist/vault-client.pyz
├── tests/                    # pytest suite (unit + protocol + artifact e2e)
├── .github/workflows/        # CI, and release-please.yml which ships releases
├── .mise/                    # pinned toolchain, dev tasks, and their lockfile
├── release-please-config.json  # how releases are cut (with its manifest)
└── pyproject.toml            # package metadata, ruff/mypy/pytest/bandit config
```

The path-selection logic lives once in `paths.py` and both roles import it, so
the agent and client can't disagree about where the socket is.

When the package is **pip-installed** instead, `[project.scripts]` exposes the
same command line as a `vault-client` console script. That name satisfies
Ansible's client-script rule too.

## Using it in an Ansible project (mise)

Each Ansible project declares `vault-client.pyz` as a mise tool. mise downloads
that version from this repository's GitHub releases, so no vendored code lands
in the project, and the version bump is a one-line change.

### 1. Wire up mise

Add this to the consumer repo's mise config (`.mise/config.toml` or
`.mise.toml`). Keep the identity list in mise `[env]` (**not** in a committed
`ansible.cfg`) so it only exists inside a developer's mise-activated shell — AWX
never sees it.

```toml
[tools]
"github:ohioit/csi-vault-client-python" = "1.0.0"

[env]
# Only try the secret whose id matches the encrypted data's id.
ANSIBLE_VAULT_ID_MATCH = true

# Full path to the vault-client.pyz that mise installed. Ansible needs a real
# path and doesn't search PATH (a mise shim won't do either). The `if` keeps
# mise from failing on a fresh clone, before the tool is installed.
VAULT_CLIENT = { value = "{% set t = tools['github:ohioit/csi-vault-client-python'] %}{% if t %}{{ t.path }}/vault-client.pyz{% endif %}", tools = true }

# One entry per vault-id your project uses.
ANSIBLE_VAULT_IDENTITY_LIST = { value = "dev@{{ env.VAULT_CLIENT }},prod@{{ env.VAULT_CLIENT }}", tools = true }

[tasks.vault]
description = "Prompt for each vault identity and cache it in memory for this session"
run = "vault-client.pyz start"

[tasks."vault:status"]
description = "Show which vault identities are currently cached"
run = "vault-client.pyz status"

[tasks."vault:clear"]
description = "Wipe cached vault passwords from memory"
run = "vault-client.pyz stop"
```

Both variables need `tools = true`. mise fills in ordinary `[env]` entries
before it resolves tools, so `tools[...]` isn't defined yet. `tools = true`
delays an entry until after that. `ANSIBLE_VAULT_IDENTITY_LIST` needs it too,
because it uses `VAULT_CLIENT`, which only exists in that later pass.

Until the tool is installed, the list is `dev@,prod@`. Run `mise run vault` or
`mise install` to fill it in. `$VAULT_CLIENT status` checks the exact file
Ansible will call.

### 2. Authenticate to GitHub

This repository is internal, so mise needs a GitHub token to download the
release. If you're signed in with `gh`, mise may be able to use that login;
otherwise export `MISE_GITHUB_TOKEN` or `GITHUB_TOKEN`. A fine-grained token
needs **Contents: read** on this repository. Run `mise token` to see which token
mise would use. See the
[mise token docs](https://mise.jdx.dev/dev-tools/github-tokens.html).

Devcontainers need a token too, for whichever step first installs the tool.

### 3. Daily use

```bash
mise run vault            # prompts once per identity, caches in memory
ansible-playbook site.yml # ...decrypts silently for the rest of the session

mise run vault:status     # what's cached right now?
mise run vault:clear      # wipe it (e.g. before stepping away)
```

On a fresh clone, `mise run vault` installs the tool itself, so there's no
separate install step. An `ansible-playbook` run before that sees an empty
identity list.

Cached passwords expire **4 hours** after you prime them by default, so a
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

### Updating to a new version

Change the version in `[tools]` and commit it. Teammates get the new version the
next time mise installs tools, and the identity list follows it automatically.

Running agents aren't affected until the next `mise run vault`, and the wire
protocol is what connects the two, so a brief mix of versions is harmless as
long as that protocol hasn't changed.

### Migrating from git subtree

In each consumer repo:

1. Replace the mise config's identity list and `vault*` tasks with the block in
   [Wire up mise](#1-wire-up-mise). Keep your own vault-id labels.
2. Remove the vendored copy: `git rm -r vault-tooling`.
3. If a `devcontainer.json` sets `ANSIBLE_VAULT_IDENTITY_LIST`, update it as
   described in
   [Editor extensions and the mise environment](#editor-extensions-and-the-mise-environment).
4. Run `mise run vault:clear`, then `mise run vault`, and decrypt something to
   confirm it works.

The `vault-agent.py` and `vault-client.py` scripts no longer exist in this
repository, so stop running `git subtree pull` for it. Old subtree history in
consumer repos can stay where it is.

## Runtime compatibility

- **Development and CI** for this repository run on **Python 3.15** (see
  [`.mise/config.toml`](.mise/config.toml) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml)),
  which is what `requires-python` in [`pyproject.toml`](pyproject.toml)
  advertises for pip-installing the package.
- **`vault-client.pyz` runs under whatever `python3` is first on `PATH`** — which
  in a devcontainer may be older than 3.15. The runtime code is therefore
  written to be compatible back to **Python 3.9** (it uses
  `from __future__ import annotations` and avoids syntax newer than 3.9 at
  runtime), and depends only on the standard library. `mise run test:compat`
  runs the built file's end-to-end tests on each of 3.9 to 3.15, in CI as well.

## Security notes

- **Nothing is written to disk.** The only file on disk is the socket, inside a
  `0700` per-user directory (`$XDG_RUNTIME_DIR/...` on Linux, `$TMPDIR/...` on
  macOS). The socket itself is `0600`.
- **Other local users are blocked** by the `0700` directory, plus a peer-UID
  check on the socket on Linux (`SO_PEERCRED`).
- **Time-boxed by default.** Secrets expire 4 hours after priming, so a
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
  `vault-client.pyz` prefers that over the agent, so non-interactive runs work
  with no agent and no code changes. The job needs `MISE_GITHUB_TOKEN` or
  `GITHUB_TOKEN` to install the tool, and a token that can read this repository.

## Developing this repository

[mise](https://mise.jdx.dev/) pins the toolchain and runs tasks, and
[uv](https://docs.astral.sh/uv/) manages dependencies.

```bash
mise trust        # trust this repo's mise config (once per machine)
mise install      # install the pinned tools
mise run init     # create the venv and install dev dependencies (uv sync)
mise run check    # run the full quality gate
```

| Command | Description |
| --- | --- |
| `mise run fmt` | Format code with Ruff |
| `mise run lint` | Every linter: Ruff, actionlint and zizmor |
| `mise run typecheck` | Static type-check with mypy (strict) |
| `mise run test` | Run the pytest suite with coverage |
| `mise run test:compat` | Run the built file's end-to-end tests on Python 3.9 to 3.15 |
| `mise run security` | Run bandit and pip-audit |
| `mise run check` | Full local quality gate: everything CI runs |
| `mise run check-no-test` | Quality gate without pytest |
| `mise run build` | Build `dist/vault-client.pyz` |
| `mise run build:smoke` | Build it and check that it runs |

`mise run build` uses `uv run --no-project --python .venv`. The script needs only
the standard library, so nothing third-party gets installed or can touch the
release file, and it fails if mise's Python and `.venv` are missing instead of
falling back to a system Python.

`mise run lint:ruff`, `lint:actionlint` and `lint:zizmor` run one linter each.
zizmor's online audits need a `GH_TOKEN`; without one, they're skipped.

**Where to edit:** put logic in `src/csi_vault_client/`. After any change, run
`mise run check`.

**Changing tools:** edit [`.mise/config.toml`](.mise/config.toml), run `mise lock`,
and commit `.mise/mise.lock` with it. mise fails if the two don't match, locally
as well as in CI. That includes one-off commands like `mise x node@22` in this
repository, so run those from somewhere else.

**Changing dependencies:** use `uv add`, or edit `pyproject.toml` and run `uv lock`,
then commit `uv.lock` with it. The mise tasks run uv with `--locked`, so they fail
if the lockfile is out of date instead of rewriting it.

CI jobs install only the tools they list, and `mise run` doesn't install anything
else there. If a task starts needing a new tool, add it to that job's `tools` in
[`ci.yml`](.github/workflows/ci.yml) or
[`release-please.yml`](.github/workflows/release-please.yml), which share the same
layout. Otherwise the job fails with `command not found`, even though the task
works locally.

To try a local build in a consumer project, run `mise run build` and point that
project's `ANSIBLE_VAULT_IDENTITY_LIST` at the file in `dist/`.

## CI

[`ci.yml`](.github/workflows/ci.yml) runs on pull requests and on `main`. Each job
installs only the locked tools it lists and runs one mise task, so anything that
fails in CI can be rerun locally with the same command. `mise run check` runs them
all:

| Job | Task |
| --- | --- |
| Ruff | `lint:ruff` |
| Actionlint | `lint:actionlint` |
| Zizmor | `lint:zizmor` |
| Mypy | `typecheck` |
| Pytest | `test` |
| Zipapp on supported Pythons | `test:compat` |
| Security | `security` |
| Build | `build:smoke` |

`Build Success` reports the overall result. It also passes when the jobs are
skipped, which is what happens on release pull requests.

## Releasing

Releases are automated by
[release-please](https://github.com/googleapis/release-please), through
[`release-please.yml`](.github/workflows/release-please.yml):

1. Every merge to `main` with a releasable commit opens or updates a
   `chore(release): X.Y.Z` pull request. It bumps the version and writes
   `CHANGELOG.md`.
2. **Merge that pull request to release.** That creates the `X.Y.Z` tag and
   GitHub release, then builds `vault-client.pyz` from the tag, smoke tests it, and
   attaches it to the release.

Builds are reproducible: the same source gives the same bytes, whichever Python
builds it. To check a release, run `mise run build` on its tag and compare the
result with the release's file. Re-running the release job re-uploads the same
file, so its checksum doesn't change.

If attaching the file fails, re-run the failed job. Keep `vault-client.pyz` as the
**only** asset on the release: consumers declare the tool without an
`asset_pattern`, so mise has to be able to pick the file unaided. Releases before
`1.0.0` have no asset and can't be installed this way.

**Squash merge pull requests**, and check the commit title in the merge dialog.
That title decides the version, and it needs to follow
[Conventional Commits](https://www.conventionalcommits.org):

| Title | Release |
| --- | --- |
| `fix: ...` | patch |
| `feat: ...` | minor |
| `feat!: ...` or `fix!: ...` | major |
| `chore`, `ci`, `docs`, `refactor`, `build`, `test`, ... | patch |

A title that doesn't follow the format is left out of the changelog and doesn't
count towards a release.

Renovate is set up with `:semanticCommits`, so its pull requests are titled
`chore(deps): ...` and count as patches. A Renovate merge therefore opens or
updates the release pull request, but nothing ships until that's merged too.

Release-please authenticates as a GitHub App, through the `RELEASE_BOT_CLIENT_ID`
and `RELEASE_BOT_PRIVATE_KEY` repository secrets. A pull request opened with
`GITHUB_TOKEN` wouldn't trigger CI.

## Tests

The suite lives in [`tests/`](tests) and mirrors the package:

- `test_paths.py` — runtime dir / socket path selection, including the AF_UNIX
  length-limit fallback.
- `test_protocol.py` — the JSON wire protocol, exercised over real sockets.
- `test_client.py` — env-override resolution, agent-lookup failures, and the
  client CLI's exit codes.
- `test_cli.py` — dispatch between the agent and client roles, and rejecting
  unknown commands.
- `test_agent.py` — label parsing, prompting (with `getpass` patched), peer
  authorization, request handling over an in-process socketpair, the accept
  loop and TTL expiry, lifecycle helpers, every subcommand, and a **full
  end-to-end test** (`test_start_daemon_end_to_end`) that forks a real daemon,
  fetches a password back through the client over the socket, and stops it.
- `test_entrypoints.py` — the `python -m` guards and the console script.
- `test_build_zipapp.py` — the build script, what goes into the archive, and that
  rebuilding gives identical bytes.
- `test_release_config.py` — every file release-please maintains still has the
  same version, and still exists where its config says.
- `test_zipapp.py` — the **built `vault-client.pyz`** run as a separate process:
  its exit codes, Ansible's naming rule, a build under another Python giving the
  same bytes, and a full `start` / lookup / `status` / `stop` lifecycle typed
  through a real pty. Set `$ZIPAPP_TEST_PYTHON` to run
  it under another interpreter.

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
mise run test                               # whole suite + coverage (via mise)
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

The end-to-end tests need `os.fork` and a Unix socket, so they are automatically
**skipped on platforms without `fork()`** (native Windows; use WSL). Their daemon
work happens in another process, whose lines never reach the parent's coverage
numbers — the in-process daemon tests above cover them instead. Coverage of
`src/` and `scripts/` is **100%**, and the run fails below that
(`--cov-fail-under=100`).

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `no vault agent is running for vault-id 'x'` | Run `mise run vault`. |
| `no password cached for vault-id 'x'` | That label wasn't primed — check `ANSIBLE_VAULT_IDENTITY_LIST`, re-run `mise run vault`. |
| `ANSIBLE_VAULT_IDENTITY_LIST is not set` | You're not in the mise env, or the tool isn't installed yet: `mise trust` / `mise install`, or pass labels: `mise run vault -- dev prod`. |
| Prompt doesn't appear | You need a terminal (TTY). Don't run `mise run vault` from a non-interactive context. |
| Wrong password after switching projects | The shared agent was re-primed by another project; run `mise run vault` in this one. |
| Want a clean slate | `mise run vault:clear`, then `mise run vault`. |
| `no valid ansible vault config found` when en/decrypting from your editor | The editor extension runs outside your mise env — see [Editor extensions and the mise environment](#editor-extensions-and-the-mise-environment). |
| `vault-client.pyz: command not found` | The tool isn't active here: run `mise install`, and check `mise trust`. |
| `mise install` fails with `403` or `404` for this repository | mise has no token that can read it — see [Authenticate to GitHub](#2-authenticate-to-github). |
| `mise install` finds no matching asset | That version was released before `1.0.0`, or the release workflow failed. Check the release has `vault-client.pyz` attached. |
| `unknown command` | Only `start`, `status`, `stop` and `--vault-id` are accepted. |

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
  for local machines.* It reads the workspace's mise config, resolves the
  `[env]` block, and hands those variables to the tooling other extensions run.
  Works for every repo regardless of how VS Code was launched, with no per-repo
  configuration.
- **Devcontainers:** use the mise extension above if you can. Otherwise set the
  variable in `devcontainer.json` `remoteEnv` with an absolute path. mise's
  templates don't expand here, and the install path contains the version, so
  this has to change with every version bump. This assumes mise's default data
  directory:

  ```jsonc
  "remoteEnv": {
    "ANSIBLE_VAULT_IDENTITY_LIST": "dev@${containerEnv:HOME}/.local/share/mise/installs/github-ohioit-csi-vault-client-python/1.0.0/vault-client.pyz"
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
