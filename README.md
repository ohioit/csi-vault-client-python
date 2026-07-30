# Python Repository Template

A practical starter template for OIT Python repositories with reproducible tooling,
quality gates, and security checks built in.

- [Python Repository Template](#python-repository-template)
    - [TL;DR](#tldr)
    - [Disable Testing In Your Cloned Repo](#disable-testing-in-your-cloned-repo)
        - [Local only (keep CI unchanged)](#local-only-keep-ci-unchanged)
        - [Local + GitHub Actions (disable tests everywhere)](#local--github-actions-disable-tests-everywhere)
    - [Naming and Basics](#naming-and-basics)
    - [Quick Start](#quick-start)
        - [1. Create a repository from this template](#1-create-a-repository-from-this-template)
        - [2. Install local prerequisites](#2-install-local-prerequisites)
        - [3. Clone repository and install toolchain](#3-clone-repository-and-install-toolchain)
        - [4. Ensure mise activation is configured in your shell](#4-ensure-mise-activation-is-configured-in-your-shell)
        - [5. Initialize project environment](#5-initialize-project-environment)
        - [6. Validate environment](#6-validate-environment)
    - [Day-to-Day Commands](#day-to-day-commands)
    - [VS Code Setup](#vs-code-setup)
    - [Workstation Preparation Notes](#workstation-preparation-notes)
        - [Linux and macOS](#linux-and-macos)
        - [Windows](#windows)
    - [CI and Automation](#ci-and-automation)
    - [What You Can Remove After Cloning](#what-you-can-remove-after-cloning)
    - [If Setup Goes Sideways](#if-setup-goes-sideways)
    - [Official Documentation](#official-documentation)
    - [Next Steps](#next-steps)

## TL;DR

Fastest path to productive local development:

```bash
mise trust
mise install
just init
just check
```

If you already know what you are doing, that is usually enough.

## Disable Testing In Your Cloned Repo

If your team is not writing tests yet, disable them in your cloned repository with
one of these options.

### Local only (keep CI unchanged)

Use this when you want to move quickly on your machine but still keep CI test
enforcement.

1. Run `just check-no-test` instead of `just check`.
2. Optionally avoid running `just test` until you are ready.

This keeps local linting, type checks, and security checks active.

### Local + GitHub Actions (disable tests everywhere)

Use this when your cloned repo should not require tests yet.

1. Use `just check-no-test` for local checks.

1. Edit [.github/workflows/ci.yml](.github/workflows/ci.yml) and remove the `Pytest` step.

1. If removing the [tests](tests) folder, update type checks to avoid test paths.
In [justfile](justfile), change `uv run mypy src tests` to `uv run mypy src`.
In [.github/workflows/ci.yml](.github/workflows/ci.yml), change `uv run mypy src tests` to `uv run mypy src`.

1. Optional cleanup in [pyproject.toml](pyproject.toml): remove `pytest` and
`pytest-cov` from dev dependencies, and remove `[tool.pytest.ini_options]`.

Recommended follow-up: create a ticket to re-enable tests later so test coverage
does not get lost long-term.

## Naming and Basics

Use these conventions when creating a new repo from this template:

- repository name:
    - use lowercase and hyphens, for example `team-service-api`
- package directory name under [src](src):
    - use lowercase and underscores, for example `team_service_api`
- project metadata in [pyproject.toml](pyproject.toml):
    - set `project.name` to your distribution/package name
    - update `description`, `version`, and wheel package path
    - update Ruff first-party import list in `known-first-party`
- tests:
    - mirror package layout under [tests](tests)
    - use filenames like `test_<unit>.py`

Recommended first edits right after cloning:

1. Rename [src/example_pkg](src/example_pkg) to your package name.
2. Update package imports and `known-first-party` in [pyproject.toml](pyproject.toml).
3. Update project metadata (`name`, `description`, `version`) in [pyproject.toml](pyproject.toml).
4. Run `just check` and fix any import/name fallout.

## Quick Start

Use this path if you want the shortest route to a usable repository.

### 1. Create a repository from this template

On GitHub, select Use this template, then Create a new repository.

Choose owner, visibility, and a repository name that matches your team/project
standards, then create and clone your new repository.

### 2. Install local prerequisites

Required:

- git: <https://git-scm.com/downloads>
- mise (toolchain manager): <https://mise.jdx.dev/getting-started.html>

Recommended:

- VS Code: <https://code.visualstudio.com/>

### 3. Clone repository and install toolchain

From repository root:

```bash
mise trust
mise install
```

What this does:

- trusts local mise config for this repo
- installs pinned tools from .mise.toml (Python, uv, just)

### 4. Ensure mise activation is configured in your shell

If this is your first time using mise, run:

```bash
mise activate --help
```

Then add the appropriate activation line to your shell profile.

Examples:

```bash
# bash
grep -qxF 'eval "$(mise activate bash)"' ~/.bashrc || echo 'eval "$(mise activate bash)"' >> ~/.bashrc

# zsh
grep -qxF 'eval "$(mise activate zsh)"' ~/.zshrc || echo 'eval "$(mise activate zsh)"' >> ~/.zshrc

# fish
mkdir -p ~/.config/fish
grep -qxF 'mise activate fish | source' ~/.config/fish/config.fish || echo 'mise activate fish | source' >> ~/.config/fish/config.fish
```

Open a new shell after updating your profile.

### 5. Initialize project environment

```bash
just init
```

Then run the full local quality gate:

```bash
just check
```

### 6. Validate environment

Useful checks:

```bash
python --version
uv --version
just --version
```

## Day-to-Day Commands

| Command | Description |
| --- | --- |
| `just fmt` | Format code with Ruff |
| `just lint` | Lint and format check with Ruff |
| `just typecheck` | Static type check with mypy |
| `just test` | Run test suite with pytest |
| `just security` | Run bandit and pip-audit |
| `just check` | Run the full local quality gate |
| `just check-no-test` | Run quality gate without pytest |

## VS Code Setup

When you open this repository in VS Code, install the recommended extensions
from .vscode/extensions.json if prompted.

Core extensions for this template:

- Python (`ms-python.python`)
- Pylance (`ms-python.vscode-pylance`)
- Mypy Type Checker (`ms-python.mypy-type-checker`)
- Ruff (`charliermarsh.ruff`)
- markdownlint (`davidanson.vscode-markdownlint`)
- Code Spell Checker (`streetsidesoftware.code-spell-checker`)
- CSpell Bundled Dictionaries (`streetsidesoftware.code-spell-checker-cspell-bundled-dictionaries`)

Workspace defaults are configured in .vscode/settings.json.

## Workstation Preparation Notes

### Linux and macOS

Linux and macOS are preferred development environments for this repository.
Follow the Quick Start steps as-is.

### Windows

If you use Windows, run the Python toolchain in WSL for best compatibility:

- WSL docs: <https://learn.microsoft.com/windows/wsl/>

After WSL setup, follow the same Quick Start steps inside your Linux
distribution.

## CI and Automation

Included workflows and automation:

- CI workflow: .github/workflows/ci.yml
    - runs Ruff, mypy, pytest, bandit, and pip-audit on push/PR
- Labeler workflow: .github/workflows/labeler.yml
    - applies labels based on .github/labeler.yml
- Renovate config: .renovaterc.json5
    - enables dependency update automation once Renovate is enabled on the repo

Dependencies are pinned in uv.lock for reproducible local and CI installs.

## What You Can Remove After Cloning

Depending on your project, these are common safe removals or replacements:

- replace always:
    - [src/example_pkg](src/example_pkg) (rename to your real package)
    - [tests/test_smoke.py](tests/test_smoke.py) (replace with real tests)
- remove if not using:
    - Labeler workflow and config:
        - [.github/workflows/labeler.yml](.github/workflows/labeler.yml)
        - [.github/labeler.yml](.github/labeler.yml)
    - Renovate config:
        - [.renovaterc.json5](.renovaterc.json5)
    - VS Code folder if your team does not commit editor settings:
        - [.vscode](.vscode)
    - test scaffolding, only if you intentionally disable tests:
        - [tests](tests)

Keep these unless you intentionally replace them with equivalents:

- [pyproject.toml](pyproject.toml)
- [justfile](justfile)
- CI workflow in [.github/workflows/ci.yml](.github/workflows/ci.yml)

## If Setup Goes Sideways

If your environment gets out of sync, rebuild from a clean virtual environment:

```bash
rm -rf .venv
mise install
mise exec -- uv sync --group dev
```

Then re-run:

```bash
just check
```

## Official Documentation

Core references to keep handy:

- Python docs: <https://docs.python.org/3/>
- Packaging Python projects: <https://packaging.python.org/en/latest/tutorials/packaging-projects/>
- uv docs: <https://docs.astral.sh/uv/>
- Ruff docs: <https://docs.astral.sh/ruff/>
- mypy docs: <https://mypy.readthedocs.io/en/stable/>
- pytest docs: <https://docs.pytest.org/en/stable/>
- bandit docs: <https://bandit.readthedocs.io/en/latest/>
- pip-audit docs: <https://pypi.org/project/pip-audit/>
- hatchling docs: <https://hatch.pypa.io/latest/build/>
- mise docs: <https://mise.jdx.dev/>
- just manual: <https://just.systems/man/en/>

## Next Steps

After initial setup, complete these repository-specific updates:

1. Rename src/example_pkg to your real package name.
2. Update name, version, and description in pyproject.toml.
3. Update packages under [tool.hatch.build.targets.wheel] in pyproject.toml.
4. Update known-first-party under [tool.ruff.lint.isort] in pyproject.toml.
5. Update .github/CODEOWNERS for your team.
6. Enable branch protections on main and require passing CI checks.
