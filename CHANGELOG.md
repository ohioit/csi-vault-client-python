# Changelog

## [1.0.0](https://github.com/ohioit/csi-vault-client-python/compare/v0.1.6...1.0.0) (2026-12-07)


### ⚠ BREAKING CHANGES

* vault-agent.py and vault-client.py no longer exist, and this repository can't be consumed as a git subtree. Consumers must install vault-client.pyz through mise and update their identity list and vault tasks. See "Migrating from git subtree" in the README.

### Features

* ship as a single-file zipapp installed through mise ([#59](https://github.com/ohioit/csi-vault-client-python/issues/59)) ([b0b6db7](https://github.com/ohioit/csi-vault-client-python/commit/b0b6db721250dc5221a38a47c9b8817359925dab))
