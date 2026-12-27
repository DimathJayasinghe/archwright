# Architecture map check

The repository has no CI configuration. The pre-commit hook runs
`python3 tools/map_check.py mark docs/architecture-map.md` and stages reviewed map marks and the
lock file. Configure the hook path once in each clone:

```sh
git config core.hooksPath .githooks
```

To check without changing files, run:

```sh
python3 tools/map_check.py check docs/architecture-map.md
```

If the hook marks a row stale, inspect the cited code and update the map before accepting the
change. To accept changed citations after review, run `python3 tools/map_check.py accept` with the
updated citation(s), then run the check again. The lock records hashes of cited blocks and a list
of tracked source files; it does not store source code.
