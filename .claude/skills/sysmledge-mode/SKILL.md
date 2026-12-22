---
name: sysmledge-mode
description: Use when changing this repo's design or code: the SysMLEdge desk is the truth and sysml-models/ is an export-only backup.
---

# SysMLEdge mode (FRA)

- Design truth: SysMLEdge desk, projectId `dso-x2014a-fra`. Read it with the desk read tools (rev_status, ask, gql, pin_map); state projectId and rev.sha when you cite it.
- `sysml-models/` is the exported backup. Never edit it by hand and never in a code PR.
- Model changes: stage on the desk (stageEdit or stageDelta); only the owner Saves. Re-export the backup afterwards in its own PR.
- Code changes: one branch and one PR per change, owner merges, never push to `main`.
- Public repo: no customer or lab names, task ids, internal hosts, IPs, keys or tickets.
- Run `python -m pytest -q`, `ruff check .`, `python -m mypy` before the PR.
