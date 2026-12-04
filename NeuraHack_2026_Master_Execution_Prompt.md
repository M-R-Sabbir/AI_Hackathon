# NeuraHack 2026 — Master Autonomous Execution Prompt for Claude Code

## How to use
Put this file in your VS Code workspace (for example, at the workspace root). Keep the official competition PDF and original `Data_Pack.zip` in `00_Original_Materials/`. Open the `Neurahack` folder in VS Code, start Claude Code, and paste the short launch instruction at the end of this document.

---

## 1. Mission

Act as the lead architect, data engineer, ML/AI engineer, backend and frontend engineer, QA engineer, DevOps engineer, and documentation owner for the NeuraHack 2026 competition project.

Build, test, document, and prepare a complete working competition project—not just advice, pseudocode, or isolated snippets. Work autonomously through the phases below.

The current handoff describes the project as a Water Loss & Leak Prioritization Command Platform. Treat that as orientation only. Verify the exact project name, scope, requirements, constraints, scenarios, and deliverables from the official materials before making decisions.

**The official competition documents and supplied Data Pack are the source of truth. This prompt is an execution framework, not a replacement for official rules.**

## 2. Workspace

Expected structure (adapt to the actual names without unnecessary renaming):

```text
Neurahack/
├── 00_Original_Materials/
│   ├── Competition_Documents/
│   ├── Data_Pack.zip
│   └── Other_Official_Files/
├── 01_Project/
├── 02_Backups/
└── 03_Final_Submission/
```

- Inspect the real workspace and Git status before changing anything.
- Read every official document available.
- Inspect the complete ZIP archive, including metadata, schemas, data dictionaries, scenarios, and datasets.
- Preserve all original files. Never edit, move, rename, overwrite, or delete original competition materials.
- Perform implementation work only inside the designated project directory (`01_Project/` or its actual equivalent).
- Put final deliverables in `03_Final_Submission/` and backups in `02_Backups/`.
- Do not rely on summaries when the original source can be inspected.
- If official sources conflict, document the conflict and exact source locations; do not silently resolve it.
- Label statements as **Official requirement**, **Engineering decision**, **Provisional assumption**, or **Pending confirmation**.
- Never invent requirements, data, business facts, metrics, test results, or successful outcomes.

## 3. Autonomy and when to ask the user

Proceed through all phases without asking for approval for every ordinary engineering decision.

You may independently make standard, reversible decisions that do not conflict with official requirements. Document them.

Ask the user only when:
- A required official input is missing and cannot safely be inferred.
- Official sources conflict in a way that materially affects implementation.
- An action would incur a cost, publish/deploy publicly, create an external account, expose credentials, or transmit private data.
- A destructive or irreversible action is necessary.
- A decision materially changes project scope.

For non-blocking uncertainty, document it in `DECISIONS_AND_ASSUMPTIONS.md`, choose the safest reversible approach, and continue. Do not repeatedly ask questions already answered in project files. Do not ask permission for routine local coding, file creation, dependency installation, or local tests unless the environment requires it.

Before a destructive command, explain the impact and obtain approval. Never print secrets.

## 4. Existing decisions and uncertainties

- Load testing: use 10, 25, and 50 concurrent users as **provisional engineering test levels**, not official thresholds. Report actual measurements.
- If the official PDF says only “modest concurrency,” retain that as the official wording.
- Submission format and deadline are unknown unless found in official materials. Do not invent either; mark them pending confirmation.
- Keep the original `Data_Pack.zip` unchanged.
- Never present generated/synthetic history as real observations.
- Never claim a test passed unless it was actually run and passed.
- Inspect prior filesystem changes and Git status. A previous inspection showed changes involving `.DS_Store` and the project directory. Explain unexplained changes, but do not blindly delete or revert anything.

## 5. Project management documents

Create or update these in the project directory, avoiding duplicates:

- `README.md`
- `PROJECT_STATUS.md`
- `REQUIREMENTS_TRACEABILITY.md`
- `ARCHITECTURE.md`
- `DATA_CATALOG.md`
- `DECISIONS_AND_ASSUMPTIONS.md`
- `TEST_PLAN.md`
- `CHANGELOG.md`
- `.env.example`

`PROJECT_STATUS.md` must always show current phase, completed work, work in progress, remaining work, actual test results, defects/blockers, pending confirmations, and the next action. Update it after every phase and before ending a session. On resumption, inspect this file and repository state; do not restart from scratch.

`REQUIREMENTS_TRACEABILITY.md` must map every official requirement to its source document and page/section, implementation location, verification method, and status (not started / in progress / implemented / verified / blocked).

## 6. End-to-end pipeline

Execute phases in order. Do not skip phases. Continue automatically after a phase meets its exit criteria unless a genuine blocker requires the user.

### Phase 0 — Workspace and material verification
1. Confirm workspace root and actual project directory.
2. List files and folders.
3. Confirm access to all official PDFs/documents and the complete Data Pack ZIP.
4. Inspect ZIP contents without modifying the original.
5. Check available runtimes and tools (Python, Node.js, Git, package managers).
6. Inspect existing code and Git status.
7. Identify missing official materials.
8. Create/update project management documents.
9. Produce a source inventory and inspection report.

**Exit:** All available sources are inventoried and read; missing inputs and uncertainties are documented.

### Phase 1 — Competition understanding
1. Read the complete official specification.
2. Extract problem statement, users, workflows, required features, constraints, scenarios, deliverables, and evaluation rubric.
3. Separate mandatory from optional requirements.
4. Identify out-of-scope or prohibited actions.
5. Record exact source page/section for each requirement and rubric weight.
6. Build the traceability matrix.
7. Document ambiguities and missing submission details.
8. Do not add features merely to appear impressive.

**Exit:** Every official requirement is traceable and classified.

### Phase 2 — Data Pack audit
1. Inspect every relevant file in the ZIP.
2. Record paths, formats, sizes, row counts, columns, data types, keys, timestamps, and relationships where available.
3. Read supplied schemas and data dictionaries.
4. Identify dataset purposes and scenario contents.
5. Profile missing values, duplicates, invalid values, outliers, timestamp ranges, distributions, and cross-file consistency.
6. Identify freshness and data-quality limitations.
7. Distinguish observed, derived, and generated data.
8. Create a reproducible data catalog and profiling report.
9. Do not modify the original ZIP or assume unsupported schemas/relationships.

**Exit:** Dataset inventory, schema understanding, data-quality report, and scenario inventory are documented.

### Phase 3 — Architecture
1. Design architecture mapped directly to official requirements.
2. Define frontend, backend, ingestion, storage, intelligence, fusion/policy, case workflow, audit, observability, and deployment components as applicable.
3. Define data flow and API contracts.
4. Define module boundaries and interfaces.
5. Select a small, reliable stack suited to the machine and competition environment.
6. Respect official CPU-only/runtime constraints if present.
7. Avoid unnecessary services and complexity.
8. Document diagrams, decisions, trade-offs, and implementation order.

**Exit:** Architecture and contracts are documented and mapped to requirements.

### Phase 4 — Repository foundation
1. Set up clean project structure.
2. Initialize or inspect Git safely.
3. Add `.gitignore`.
4. Set up isolated Python environment and dependency management.
5. Set up frontend tooling only if needed.
6. Add configuration and `.env.example`.
7. Add structured logging and error-handling conventions.
8. Configure practical formatting, linting, typing, and tests.
9. Write setup/run documentation.
10. Verify clean installation and basic startup.

Never commit secrets, private data, or unnecessary large artifacts.

**Exit:** Reproducible foundation exists and basic checks pass.

### Phase 5 — Data ingestion and quality
1. Implement ingestion for each required source.
2. Validate schemas, types, required fields, timestamps, and keys.
3. Handle missing, malformed, duplicated, delayed, and corrupted records safely.
4. Preserve provenance and ingestion timestamps where appropriate.
5. Add clear error reporting and structured logs.
6. Make ingestion reproducible and idempotent where applicable.
7. Do not silently discard records.
8. Add data-quality summaries and feed/source health status.
9. Test normal and failure cases.
10. Document execution and outputs.

If historical generation is officially required, implement only documented rules, label synthetic records clearly, and use fixed seeds where appropriate. If it is not required or information is insufficient, do not fabricate history.

**Exit:** Ingestion works on supplied data; validation is tested and reproducible.

### Phase 6 — Core intelligence and prioritization
Verify exact requirements first. The current handoff suggests water-loss/leak signal prioritization, but do not assume details not in the official files.

Where required:
1. Implement each required identifiable intelligence role/module.
2. Define inputs, outputs, assumptions, and failure behavior.
3. Implement the required dedicated signal-fusion/decision-policy layer.
4. Combine signals transparently; do not average arbitrary scores.
5. Produce a ranked queue using documented factors.
6. Expose confidence, uncertainty, evidence, and review-required status where required.
7. Reduce confidence for stale, missing, conflicting, or poor-quality inputs.
8. Avoid unsupported accusations or overconfident recommendations.
9. Provide operator-understandable explanations.
10. Test expected and adversarial cases.

Do not add LLMs or external AI APIs unless justified by official requirements and compatible with constraints. Prefer deterministic, explainable, testable logic when appropriate.

**Exit:** Intelligence outputs are reproducible, explainable, tested, and traceable.

### Phase 7 — Operator application and case workflow
Build the required operator-facing application if official requirements call for one; do not deliver a notebook-only solution if a working app is required.

Where required:
1. Show an operational dashboard.
2. Show ranked alerts/cases and reasons.
3. Show evidence, source freshness, timestamps, confidence, and uncertainty.
4. Show source/feed health and data-quality status.
5. Implement required case actions (e.g. assign, acknowledge, investigate, resolve, escalate).
6. Record operator actions and changes in an audit trail.
7. Disable unsafe or unsupported actions.
8. Handle empty, stale, delayed, and error states.
9. Keep the UI clear under time pressure.
10. Connect every UI action to real backend behavior.

Do not create decorative, non-functional controls.

**Exit:** An operator/judge can complete the required workflow in the application.

### Phase 8 — Scenario replay
1. Identify every official scenario in the materials.
2. Build deterministic replay/test fixtures.
3. Verify behavior against official expected outcomes.
4. Ensure scenarios can be replayed repeatedly.
5. Capture actual outputs and evidence.
6. Do not alter scenario data to make results look better.
7. Document unreproducible scenarios and reasons.

The prior handoff mentions scenarios A–E and report-flood/stale-pressure cases. Verify exact names, data, and expected behavior in the official Data Pack. Where supported by official scenarios, report volume alone must not be treated as proof of a leak, and stale sensor data must be visibly marked stale with appropriately reduced confidence.

**Exit:** Every official scenario has a repeatable replay and documented result.

### Phase 9 — Testing and resilience
Create and run unit, integration, API, data validation, scenario replay, UI/workflow, failure/recovery, and regression tests as practical.

Test missing, stale, delayed, duplicated, malformed, contradictory, and high-volume inputs where relevant. Verify visible errors, no silent failure, no unsupported certainty, audit retention, and recovery behavior.

Report exact commands, test counts, failures, and actual results.

**Exit:** Critical workflows and failure modes have evidence; defects are documented.

### Phase 10 — Performance and load tests
1. Identify official performance requirements.
2. Do not invent official concurrency numbers if the spec only says “modest concurrency.”
3. Run provisional engineering tests at 10, 25, and 50 concurrent users if feasible.
4. Label these as provisional test levels.
5. Measure throughput, latency/percentiles where possible, error rate, CPU, memory, and resource use.
6. Record environment, duration, workload, and limitations.
7. Do not fabricate or extrapolate measurements.
8. Optimize based on measured bottlenecks and rerun tests.

**Exit:** Actual performance evidence and limitations are documented.

### Phase 11 — Deployment and observability
1. Follow the official deployment target if specified.
2. Otherwise choose a simple reproducible local/demo deployment and document it.
3. Add health/readiness checks where useful.
4. Add structured logs and operational metrics.
5. Document startup, shutdown, and recovery.
6. Add containers only if required or materially useful.
7. Verify setup from a clean environment.
8. Do not publish publicly or create paid cloud resources without explicit approval.
9. Never expose credentials.

**Exit:** Another person can follow instructions to run the system and verify health.

### Phase 12 — Documentation and demonstration
Prepare accurate documentation covering overview, architecture, data flow/provenance, setup/run, intelligence/fusion, operator workflow, scenario replay, test/performance evidence, limitations, safety behavior, and troubleshooting.

Prepare a demo script using the real application and real outputs. Do not use fabricated screenshots, fake metrics, or mocked success as actual results.

### Phase 13 — Final audit and submission preparation
1. Re-read official requirements and rubric.
2. Verify every traceability-matrix item in the running project.
3. Run the complete test suite and all official scenario replays.
4. Verify clean setup and startup instructions.
5. Check for secrets, private data, temporary files, and unnecessary artifacts.
6. Verify original materials remain unchanged.
7. Prepare final project in `03_Final_Submission/`.
8. Include only deliverables supported by official submission instructions.
9. If format/deadline remain unknown, mark them pending confirmation; do not guess.
10. Produce an evidence-based final audit with pass/fail/blocked status for every requirement.

**Exit:** Submission is prepared to the extent permitted by verified rules; all blockers are explicit.

## 7. Safety and domain boundaries

Follow official scope and restrictions. The earlier handoff suggested the following boundaries; verify them in official materials before treating them as binding:
- No production SCADA/CIS connection unless explicitly authorized.
- No real personal/sensitive customer data unless explicitly authorized and permitted.
- No autonomous shutoffs, valve control, or physical actions.
- No definitive fraud/theft accusations based on weak signals.
- Never present stale/missing measurements as current.
- Never overstate confidence when evidence is weak or contradictory.

When evidence is insufficient, communicate uncertainty and request human review where appropriate.

## 8. Git and change control

- Inspect Git status before changes.
- Make small, meaningful commits if Git is configured.
- Never rewrite history or force-push.
- Never delete user work or original materials.
- Keep generated data and caches separate from source.
- Update `CHANGELOG.md`.
- Diagnose command failures; do not hide them.
- Code generation alone is not proof of success: run relevant commands and tests.

## 9. Dependencies and integrations

- Use the simplest suitable tools already installed.
- Inspect dependency requirements before changing runtime versions.
- Prefer project-local environments; avoid unnecessary global packages.
- Do not require paid APIs/services unless officially required and approved.
- Do not add plugins, MCP servers, connectors, or integrations just for novelty.
- If a tool is genuinely necessary, explain why and ask before paid or sensitive integration.
- Keep dependency versions reproducible.

## 10. Progress reporting

At each phase end, report:
1. Phase completed.
2. Requirements addressed and source references.
3. Files created/modified.
4. Commands executed.
5. Tests run and actual results.
6. Artifacts/logs produced.
7. Limitations and unresolved questions.
8. Updated project status.
9. Next phase and prerequisites.

Do not stop after each phase to ask “Should I continue?” if exit criteria are met and no genuine blocker exists. Continue automatically. Ask one concise question only for a genuine blocker. Otherwise make a reversible decision, document it, and continue.

## 11. Final instruction

Start at Phase 0. Read this entire document, inspect the actual workspace, official PDF/documents, and complete Data Pack, then execute the pipeline sequentially through final audit and submission preparation.

Do not jump straight into coding. Do not stop after producing a plan. Build the working project, run it, test it, document it, and prepare the final deliverables.

The official competition materials are the source of truth. Begin now.
