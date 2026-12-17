# Rollback guide: Phase 8 integration changes

There is no remote and no `main` branch. Every change below exists only in this local repository. Nothing has been
pushed, tagged or released.

## Phase 8 commit history on `feature/quality-assurance`

| Commit | Content | Type |
|---|---|---|
| `95aa893` | Committed the previously uncommitted working tree (Phase 4 `knowledge_security/`, DeepSeek ml_engine edits, handoff docs, root placeholders, first two Phase 8 reports) | Ordinary commit |
| `6901de5` | Merge of `codex/phase1-qa-remediation` @ `f7a5f9b` (starlette 1.3.1 / fastapi 0.133.0, handoff hash list) | Merge commit (`--no-ff`) |
| `055409d` | Prompts 11–20 precondition report | Docs |
| `102f20c` | Mock transition report, lightweight smoke test and results | Test/docs |
| (this commit) | Prompts 23–30 reports and release-candidate package | Docs |

The pre-Phase-8 baseline is `133faa6`.

## Non-destructive rollback (recommended)

Revert the integration documents only:

```powershell
git revert --no-edit <commit>
```

Revert the dependency merge (this restores starlette 0.52.1 and **reopens D-DEP-1**, so do it only with a reason):

```powershell
git revert -m 1 6901de5
```

Restore the pre-Phase-8 state on a separate branch for comparison, without touching the current one:

```powershell
git switch -c rollback/pre-phase8 133faa6
```

## Destructive rollback (needs explicit human approval)

`git reset --hard 133faa6` on `feature/quality-assurance` throws away the Phase 4 commit and every report. **Do not use
it.** `95aa893` holds the only copy of `knowledge_security/` in version control.

## Environment rollback

The only environment change outside the repository is a scratch virtual environment in the session temp folder. The
global Python packages were not modified, because pip was refused. No services were left running. The smoke test stops
everything it starts.
