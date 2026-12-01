# Changelog: gargoyle

Outcome: **partial**

Reason: install and compile passed; exec smoke failed: exit code 1; last log lines: File "/work/gargoyle/manager.py", line 2, in <module> \| from django.core.cache import get_cache \| ImportError: cannot import name 'get_cache' from 'django.core.cache' (/venv/lib/python3.12/site-packages/django/core/cache/__init__.py)

| Attempt | Fixer | Evidence | Files changed | Progress |
|---|---|---|---|---|
| 1 | py2to3 | *** Error compiling './example_project/settings.py'... | example_project/settings.py, gargoyle/__init__.py, gargoyle/conditions.py, gargoyle/nexus_modules.py | yes |
