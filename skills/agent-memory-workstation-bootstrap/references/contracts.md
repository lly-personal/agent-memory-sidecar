# Workstation Bootstrap 2.0 contracts

This reference owns the external Bootstrap workflow's Reconcile Plan, Deployment Pack, and Project Content Identity contracts. It does not extend the Core v1 public contract surface. Scheduled Enrollment Pack (`global_owner_scout_enrollment_pack_v1`) and Host Profile (`global_owner_scout_host_profile_v1`) are retired per ADR 0084 (`v0.7.7` historical anchor).

## Cold-start source and trust boundary

The stable source identity is a release-manifest-bound Sidecar repository; a canonical Global Owner is an optional private backend.
They are capability authorities, not the host's project enrollment list. A continuity-enabled repository may expose a small
`agent-memory-bootstrap-anchor` plus a repo marketplace; public distribution requires its Anchor to resolve and verify the stable
immutable Release, checksums, manifests, and portable bundle before consuming the commit-bound source manifest. A marketplace entry
alone is not source authority. Neither surface may
contain local paths, project IDs, a fixed business-project list, Owner text, or host activation state.

Bootstrap materializes clean, reconstructable source snapshots only under the active Codex home's
`agent-memory/sources/{sidecar,canonical_owner}` roots. It stages both sources before replacing either target. An existing managed
source must have the expected normalized origin and a clean worktree; identity mismatch or dirty state fails closed. Active project
checkouts are never reset, cleaned, pulled, or overwritten.

All workstation deployment uses `workstation-reconcile --dry-run` followed by exact-hash apply. The reconciler constructs one desired
bundle from the Resolver receipt, byte-matching Release/source manifests and archive, embedded component versions, and portable hashes,
then observes actual Marketplace/Plugin/source/runtime/
Skill state. Fresh install, same-source repair, and `noop` are covered by the user's deployment request; Sidecar or Marketplace source
identity replacement requires one visible plan and one confirmation. There is no force path. An explicitly disabled Plugin is preserved
and blocks the reconcile. An omitted public Owner preserves an existing Owner only when its clean checkout exactly matches Core's bound
root and commit. One-sided, dirty, or mismatched state fails closed.

`managed_sources.py workstation-reconcile` owns the unified distribution, source, and host transaction: deterministic Codex JSON
readback, Plugin/Marketplace compensation, Core setup, global binding, Doctor, and per-target atomic Bootstrap/Scout installation.
It validates the Deployment Pack contract defined below before releasing rollback state. `source-cutover`, `sync-sources`, and `materialize-host` remain lower-level
strict contracts and do not gain standalone production status. Agent-authored shell sequences are not an alternative contract.
The atomic source receipt replacement is the transaction commit point; a post-commit snapshot-cleanup failure is visible but must
not roll back after a recovery copy may already have been discarded.
Dry-run and consumer verification also run a live read-only host observer through the exact managed Sidecar: current Doctor/runtime
identity, Owner parity, and physical installed Skill versions/hashes must all match. A prior receipt cannot make a drifted host `noop`
or `ready`.

The one compatibility exception is a published Anchor 1.x invocation of `source-cutover` against a complete Resolver output layout.
Bootstrap 2.0 recognizes that layout and routes the legacy subcommand and renderer to Workstation Reconcile v2, so the first upgrade
also reconciles Plugin/Marketplace. Standalone source manifests retain strict lower-level behavior.

The source manifest binds each configured source to a credential-free remote identity, ref, and full commit. Public Core mode sets
`canonical_owner=null`; on a fresh host this keeps global parity unavailable without blocking project-scope Core, while a legacy host
may retain an already exact Core-bound Owner. Private Owner authentication uses the host's existing Git credentials. Failure to
authenticate is `source_sync_blocked`, not a request for project paths and not proof that the capability is installed. Native Skill
discovery supports automatic updates; missing discovery or an explicit host requirement may need refresh. Explicit execution of
the verified portable Bootstrap and requested read-only verification can finish in the same task without proving automatic loading.

## Reconcile Plan and Deployment Pack

`agent_memory_workstation_reconcile_plan_v2` has these exact top-level fields:

```text
contract_version, bootstrap_version, status, desired_bundle, observed_distribution,
source_plan_hash, changes, blockers, confirmation_required, requires_reload, plan_hash
```

`desired_bundle` exact fields are `release_ref, source_commit, core_version, plugin_version, plugin_sha256,
bootstrap_version, bootstrap_sha256, scout_version, scout_sha256`. `observed_distribution.marketplace` exact fields are
`status, source_sha256, ref, commit`; `plugin` exact fields are `status, source_sha256, ref, version, content_sha256, enabled`.
The observer uses Codex JSON output and physical readback. A current Codex clean tracked Marketplace checkout may omit the legacy
`.codex-marketplace-install.json`; when that metadata exists it remains strictly validated, and otherwise the ref comes from the
validated tracked Marketplace manifest. None of these fields may be filled from a fixture or Agent assertion.

`agent_memory_workstation_deployment_pack_v4` has these exact top-level fields:

```text
contract_version, status, display_locale, generated_at, desired_bundle, distribution,
source_sync, host_materialization, consumer_scope, consumer_activation, limitations, pack_hash
```

An apply result uses `agent_memory_workstation_reconcile_receipt_v3` with exact
`contract_version, status, plan_hash, deployment_pack`; `deployment_pack` must satisfy the Deployment Pack contract defined above.

- `status`: `ready`, `reload_required`, `consumer_scope_drift`, `consumer_scope_bounded`,
  `distribution_reconcile_blocked`, `source_sync_blocked`, or `host_materialization_blocked`.
- `display_locale`: `zh-CN`; desired `bootstrap_version`: `2.7.0`.
- `consumer_scope`: exact fields `status, inventory_status, desktop_project_count, scanned_project_count,
  matching_skill_count, projects, limitations`; status is `not_observed`, `exact`, `drifted`, or `bounded`.
- Each consumer project has exact `project_ref, display_name, status, skills`; each Skill has exact
  `name, scope, enabled, version, content_sha256, relation`. Discovery and enablement come from native `skills/list` with
  explicit Codex home/project cwd and forceReload. Disabled candidates have unavailable version/hash and are not read by the
  project candidate check; the separate managed Plugin integrity check still reads installed Plugin files.
  Bootstrap and Scout each require one enabled, byte-matching candidate. Engineering Contract Review groups Plugin-qualified
  and standalone names; its managed Plugin-qualified entry must be found at the expected cache path, and one enabled match is
  required unless that managed entry is explicitly disabled, which is visible and allowed. Missing entries and native errors bound;
  duplicate enabled entries drift. Its expected tree comes from the verified portable archive, and an exact match carries the Plugin
  version without claiming the candidate's provenance. The extracted managed review tree must still match the verified archive,
  including when the entry is disabled. A disabled-entry notice remains in both the scope and the rendered Deployment Pack.
  Physical hash limits remain; no filesystem discovery fallback or configuration mutation. CLI catalog is not Desktop adoption.

- The ephemeral input `agent_memory_desktop_project_inventory_v1` has exact `contract_version, inventory_status, projects`; each
  item has only `display_name, path, is_git_repository`; path may be null when the native inventory has no local primary folder.
  Input paths never enter Pack output or persisted state. Native discovery owns scope traversal; Bootstrap does not replace
  native failures with directory guesses. Unsafe, oversized, concurrently changing, or unreadable enabled trees are bounded.
- `distribution` is an exact post-operation re-observation with the same Marketplace and Plugin fields as the plan.
- `source_sync` contains exact `sidecar` and `canonical_owner` receipts. Each receipt has `status`, `ref`, and `commit`; status is
  `synced`, `unchanged`, `unavailable`, or `failed`.
- `host_materialization.core` contains `status, version, source_commit, artifact_sha256`; each Skill contains
  `status, version, content_sha256`; global binding and Doctor remain separate.
- `consumer_activation` reports `desktop_reload`, `interactive_entry`, and unchanged Scheduled state. Apply returns
  `available_next_task`; read-only `--verify-consumer` with complete exact target-host consumer scope may return `verified` and
  `ready` in the same task. Drift returns `ambiguous`; bounded coverage returns `unproven`. Managed-layer blocked status
  returns `blocked`, does not request a reload, and cannot route the user to Project Scout.
- In v3, `interactive_entry=verified` and `ready` mean only that installation and project scope checks passed. The legacy
  `reload_required`, `available_next_task`, and `desktop_reload` values remain compatible installation/check-state markers, not
  observations of session loading or proof that refresh is necessary. The renderer reports only their supported evidence.
- `limitations` always retain unobserved automatic loading, natural adoption, actual experience, and other-host continuity. The
  check does not invoke Scout or judge other runs. An explicit verification request authorizes same-task continuation after apply;
  without that request installation ends without project enumeration. Do not ask for a new chat or repeated instruction.
- `pack_hash` is SHA-256 of canonical UTF-8 JSON excluding `pack_hash`.

The renderer produces one Chinese result table ordered as `desired release / Plugin distribution / source synchronization /
host materialization / project consumer scope / consumer entry conditions`. It never exposes source URLs, absolute paths, project IDs,
automation IDs, raw JSON, or credentials.

## Project Content Identity and Global Owner Rebinding

For Git projects with a usable remote (`scripts/enrollment.py inspect-project`):

```text
remote_identity = normalize(remote without credentials, query, fragment, or trailing .git)
content_identity_hash = sha256(remote_identity + "\n" + repo_relative_primary_folder)
```

The raw remote is never returned or persisted. A remote-less or non-Git project gets a host-local opaque identity (`host_local`).

Global Owner source rebinding is a separate host-materialization operation. Bootstrap may request the explicit Core rebind flag only
after the canonical managed checkout passed remote-identity, clean-tree, and commit checks. Core must still reject the migration if
the local global target no longer matches the last recorded binding; the generic `setup` path continues to reject silent rebinding.

## Transaction semantics

`inspect` synchronizes managed source snapshots and materializes Core, global binding, Bootstrap, and Scout inside one compensating transaction, making `$global-owner-scout 复盘当前项目` available immediately after readback. `verify_consumer` is strictly read-only. Scheduled `apply_enrollment` is retired per ADR 0084.
