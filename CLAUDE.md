# FRA repo rules (SysMLEdge mode)

Public repo. Keep it generic: no customer or lab names, task-tracker ids, internal hostnames, IPs, keys or tickets.

## The model is the truth
- The design lives on the SysMLEdge desk, projectId `dso-x2014a-fra`. The desk is the source of truth.
- `sysml-models/` is the exported backup only. It is not edited by hand, never by a code PR. Change the model on the desk (stage, then the owner's Save) and re-export.
- Code follows the model: part, port and requirement names map to modules (see the plan). If code and model disagree, raise it; do not patch the backup.

## Working rules
- One PR per change, branch off `main`, never push to `main`, never force-push. The owner merges.
- Layout: `src/fra/` (src layout), tests in `tests/<part>/`. Each part owns its own tests.
- Tests must pass before a PR: `python -m pytest -q`; lint `ruff check .`; types `python -m mypy` (strict on `src/fra/contracts`).
- `tests/hygiene/` scans the repo for secrets, private hosts and IPs. Do not weaken it. Only hosts in `tests/hygiene/scan.py` `ALLOWED_HOSTS` may appear.
- CI Windows job is pinned to `windows-2025` (Windows Server; approximates Windows 11).
- No instrument fixtures in `tests/conftest.py`; the simulator package provides them.
- Never commit Atelier tickets or session names.
