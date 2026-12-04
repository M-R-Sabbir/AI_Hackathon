# Release audit: neurahack-nrw-0.1.2-final (candidate)

Date: 2026-12-04. Status: **CANDIDATE**. It has not replaced `neurahack-nrw-0.1.2.zip`, and `SHA256SUMS` is unchanged. Replacing the release needs the team's approval.

## Candidate

| Item | Value |
|---|---|
| File | `03_Final_Submission/neurahack-nrw-0.1.2-final.zip` |
| SHA-256 | `de3c542b905f0fffc07fb92d4e5793ea0a6196fd67c41bf11e148a1f9b0a4b9d` (also in `SHA256SUMS.0.1.2-final`) |
| Source | `01_project`, branch `docs/release-0.1.2-final`, commit `0e24e33` (parent `5c06339` = current `main`); not merged |
| Built with | `git archive --format=zip --prefix=neurahack-nrw-0.1.2/ 0e24e33`; the ZIP comment holds the commit id |
| Contents | 140 entries, 110 files, one top-level folder `neurahack-nrw-0.1.2/` |
| Application version | Reports `0.1.1`, unchanged on purpose. Package 0.1.2 is documentation-only. |

## What changed relative to the current `neurahack-nrw-0.1.2.zip` (`5c06339`)

Checked with `diff -rq` on the extracted trees. Exactly 11 files differ, all of them Markdown. All code, tests, scripts, data, Dockerfile, `docker-compose.yml`, `.env.example`, `pyproject.toml` and `requirements.lock` are byte-identical.

| File | Change |
|---|---|
| `README.md` | The quick start runs from the extracted folder (`cd neurahack-nrw-0.1.2`, no longer `cd 01_project`): extract, `.env`, `docker compose -p nhdemo up`, health checks, URLs, and a safe stop that keeps data. New "Release and version" section (package 0.1.2 vs app 0.1.1). New "Data safety" table that labels every destructive command, with a backup command. Audit-trail caveat. Test-count legend (pytest 49, validate 18, ingest 9 runs; e2e 58 not shipped). |
| `docs/DEMO_SCRIPT.md` | Absolute `~/nh-demo/...` paths replaced by the extracted folder. Version note. The `-p neurahack stop` line marked "team laptop only". Prune caveat. Backup goes to `../`. Load-test venv note and a warning not to load a live demo. Safety rules and the Scenario E section kept. |
| `PROJECT_STATUS.md` | Restructured into: completed project work; completed release and backup work; validation evidence; items requiring organizer confirmation (PC-01..PC-05); known limitations. The outdated "in progress" section is removed. |
| `CHANGELOG.md` | "Unreleased" becomes "0.1.2: documentation and release packaging only"; lists all changes. |
| `docs/TROUBLESHOOTING.md` | "Old cases still there" no longer suggests `down -v` casually: keep them, or back up and then use the labelled destructive reset. `-p nhdemo` added to commands. New row for "wrong project name". |
| `docs/LOAD_TEST_REPORT.md` | States the numbers were measured on 0.1.0 code. Reproduce command uses `-p nhdemo`. Warnings about live-demo load and overwriting evidence. |
| `TEST_PLAN.md` | §4 note: those runs used the dev project name. "46 tests" row labelled as 0.1.0. `--quiet` note. |
| `REQUIREMENTS_TRACEABILITY.md` | DL-8 reference §5 corrected to §6. S-08 §2–3 corrected to §2–4. D-01 command. DL-S now also lists PC-05. |
| `DECISIONS_AND_ASSUMPTIONS.md` | PC-05 added. |
| `ARCHITECTURE.md` | Append-only caveat (the admin `reset_cases=true` deletes events). |
| `docs/OBSERVABILITY.md` | `-p nhdemo` on two compose commands. |

## Checks actually run (2026-12-04)

| Check | Result |
|---|---|
| `unzip -t` | No errors |
| Hygiene (`.env`, `.venv`, `*.sqlite3`, `__pycache__`, `.DS_Store`, `var/`) | None in the ZIP |
| `git diff --name-only main` | Only `.md` files |
| pytest on the fresh extraction | **49 passed** |
| `python -m neurahack.ingest --quiet all` on the fresh extraction | Exit 0 |
| `scripts/validate.py` on the fresh extraction | 18 PASS, exit 0 |
| `docker compose -p nhdemo config --quiet` (parse only, nothing started) | OK; volumes `case-db`, `app-logs` |
| Existing `SHA256SUMS` (0.1.2 ZIP) | OK, unchanged |
| `02_Backups/SHA256SUMS` (bundles, DB snapshot) | 4/4 OK |
| Original materials hashes | Unchanged (`99130d2d…`, `13e67fb5…`) |
| Live demo `nhdemo` | Not touched. `nhdemo-app-1` (`neurahack-nrw:0.1.1`) healthy; CASE-0001 still `assigned`, owner `coordinator:operator-01` |

**Not run for this candidate:**

- The HTTP e2e script (58 checks). The application code is identical to the 0.1.2 package, which passed it earlier today.
- The load test.
- A Docker build of the candidate.
- A second-machine test.

## Document backups (made before editing, read-only)

- `02_Backups/doc-backup-before-0.1.2-final-20261204T091717Z/`: the 10 docs, as on `main` `5c06339`, plus `SOURCE.txt` and `SHA256SUMS`.
- `02_Backups/doc-backup-before-0.1.2-final-20261204T092153Z/`: `docs/OBSERVABILITY.md`.

## Remaining references reviewed and kept

| Reference | Why it stays |
|---|---|
| `01_project` in `DECISIONS_AND_ASSUMPTIONS.md` D-21, `docs/ARCHITECTURE_PLAN.md` and one CHANGELOG line | Historical: the folder-name decision, a superseded draft plan, and a description of the old text |
| `TEST_PLAN.md` §4 compose commands without `-p` | A record of what was run; the new §4 note explains it |

## Open items (not resolved by this audit)

1. **Organizer confirmation, PC-05 (specification and format).** A Preliminary Round PDF (`~/Downloads/NeuraHack_2026_Preliminary_Problem_Statement.pdf`) describes a different challenge, "ScamShield BD" on Kaggle, with a prediction CSV plus a ZIP with a notebook, and lists "Final: Hackathon, 4 December 2026". This project implements the Final statement (Water Loss) in `00_Original_Materials/`. Which specification and format govern the Final submission is **not confirmed**. No claim of format compliance is made.
2. **PC-01 format, PC-02 deadline, PC-03 load thresholds, PC-04 clean or second machine:** still pending.
3. **Files outside the ZIP still describe older releases.** `SUBMISSION_NOTES.md` describes 0.1.1. `VERIFICATION_REPORT.md` says the demo "still runs 0.1.0" (it now runs 0.1.1). They were left unchanged because updating them is part of the release replacement that needs approval.
4. **Branch `docs/release-0.1.2-final` is not merged into `main`.** The old branch `docs/demo-runbook-safety` and its worktree are redundant and can be removed after approval.

## To promote the candidate (only after approval)

Not executed. Suggested order: merge the branch (`git merge --ff-only docs/release-0.1.2-final`). Move the current `neurahack-nrw-0.1.2.zip`, its folder and `SHA256SUMS` to `superseded/0.1.2-initial/`. Then decide whether the candidate keeps its `-final` file name. Update `SUBMISSION_NOTES.md` (keeping v3 as a copy) and add a bundle of `0e24e33` to `02_Backups/`.
