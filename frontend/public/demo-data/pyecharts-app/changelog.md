# Changelog: pyecharts-app

Outcome: **partial**

Reason: install and compile passed; http boot failed: the app process exited before answering; last log lines: Error response from daemon: No such container: seance-svc-f7c0cd10309a

| Attempt | Fixer | Evidence | Files changed | Progress |
|---|---|---|---|---|
| 1 | preinstall-build-dep | ModuleNotFoundError: No module named 'jupyterpip' | none | yes |
