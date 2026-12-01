# Changelog: pyecharts-app

Outcome: **partial**

Reason: install and compile passed; http boot failed: the app process exited before answering; last log lines: File "/venv/lib/python3.12/site-packages/flask/__init__.py", line 19, in <module> \| from jinja2 import Markup, escape \| ImportError: cannot import name 'Markup' from 'jinja2' (/venv/lib/python3.12/site-packages/jinja2/__init__.py)

| Attempt | Fixer | Evidence | Files changed | Progress |
|---|---|---|---|---|
| 1 | preinstall-build-dep | ModuleNotFoundError: No module named 'jupyterpip' | none | yes |
