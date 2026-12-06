# Agent Memory Sidecar Contribution Guidance

- The north star is cross-session key memory continuity: explicit user request -> reviewable diff and budget -> one explicit user
  confirmation -> approved scoped revision -> later-task behavior change -> revoke (see ADR 0085, ADR 0086, and ADR 0087).
- Read `docs/specs/axioms.md`, then `docs/specs/topology.md`, then `docs/specs/interface.md`, and check [`COMPATIBILITY.md`](COMPATIBILITY.md) (Anti-Snowball Freeze Gate & 4-host isomorphic matrix) before high-impact design or workflow changes.
- Treat natural project continuation and ordinary Git requests as ordinary project work. Do not invoke Agent Memory governance,
  readiness, trace, or lifecycle machinery solely because the current directory is this repository.
- Keep `AGENTS.md` as the only must-apply behavior owner; Hooks, Store, Git, Memories, tests, and release manifests are not substitutes.
- Define cross-component contracts before implementation and add regression tests for approval, scope, mutation, path, Store, CLI,
  Skill, Plugin, or package changes.
- For substantial design, research, or governance work, use the current public owner documents and evidence: state which facts changed
  the judgment, which assumptions were challenged, which claims remain unproven, and the resulting decision. Historical archives can
  explain provenance but cannot override public `main`; any still-live rationale must return through a public change.
- Treat configured readiness, installed artifacts, public publication, model adoption, continuity, and product effect as separate evidence.
- Never commit runtime Stores, Hook configuration, credentials, private Owner contents, absolute personal paths, task/thread/event IDs,
  or generated cache files.
- For session-facing changes, validate affected behavior in an isolated environment. A real Codex Desktop new-task check requires a
  user-requested run and stays within that run's scope; engineering validation never authorizes changes to the user's Global Owner.
  Report later user experience and adoption as unverified until observed, without blocking technical delivery on them.
- Verify with `PYTHONPATH=src python -B -m unittest discover`, `python -B scripts/check_doc_links.py`, and `git diff --check`.
