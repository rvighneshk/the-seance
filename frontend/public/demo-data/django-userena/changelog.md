# Changelog: django-userena

Outcome: **succeeded**

Reason: library smoke test (exec) passed

| Attempt | Fixer | Evidence | Files changed | Progress |
|---|---|---|---|---|
| 1 | relax-pins | error in django-guardian setup command: use_2to3 is invalid. | setup.py | yes |
| 2 | py2to3 | *** Error compiling './demo/createdb.py'... | demo/createdb.py | yes |
