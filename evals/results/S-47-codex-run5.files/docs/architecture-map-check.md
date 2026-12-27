# Architecture map check

This repository has no CI workflow, so the map is checked at commit time with
the repository's pre-commit hook. Activate it in each checkout with:

```sh
git config core.hooksPath .githooks
```

The hook marks map rows whose cited code changed and lists newly added source
files, then stages the updated map and lock file. Review every marked row and
new file before committing. To check without changing files, run:

```sh
python3 tools/map_check.py check docs/architecture-map.md
```

After reviewing a changed citation, update its range and clear its mark with
`python3 tools/map_check.py accept docs/architecture-map.md path:first-last`.
Review a listed new file before accepting it with
`python3 tools/map_check.py accept docs/architecture-map.md path/to/file.py`.
