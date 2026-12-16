# Issue analysis and edge cases

> AI-assisted analysis draft. The assessment requires the candidate to independently identify, select, prioritize and analyze issues and write this file personally. These findings are assistant-generated and must not be presented as the candidate's independent work.

## Scope and evidence

The analysis began at b60e680 and has been updated for the direct-statement performance change, including the local and Google Drive adapters. Paths below are under PolygonMigration. Recommendations remain unimplemented. The new problems/test_migration_behavior.py tests characterize current behavior without changing migration logic.

Evidence is labelled as live verification, automated tests with isolated fixtures, or code reading. No claim is made that the candidate personally carried out these checks. PostgreSQL, Redis, Azure and custom checker compilation were not exercised live.

## Summary

Rank 1 is highest within its category. Severity describes impact, while rank proposes the order of attention.

| Type | Critical | High | Medium | Low | Total |
| --- | --- | --- | --- | --- | --- |
| Product issues | 0 | 3 | 0 | 0 | 3 |
| Backend code issues | 0 | 2 | 1 | 0 | 3 |

| Rank | Product | Backend code |
| --- | --- | --- |
| 1 | Incomplete tests can be reported as a successful migration | SQL transactions and external side effects share an unsafe completion boundary |
| 2 | Remigration leaves old tests and files active | Migration rules are concentrated in one large request handler |
| 3 | Migration progress and recovery are unreliable | Cache and API helpers have inconsistent identity and failure contracts |

## Product issues

### P1 — Incomplete tests can be reported as a successful migration

**Severity — High**

**Problem and evidence**

get_all_test_cases in problems/polygon_api.py catches an input/answer retrieval failure, replaces both fields with empty strings and still returns the case. Its source index and description remain, so the result resembles a normal test.

The database loops in problems/views.py skip pairs whose stripped input or output is empty. They still return a general success message without expected, saved or skipped counts. The metadata count comes from another problem.tests request and can disagree with saved records.

The modified upload_pairs in problems/storage.py verifies types but accepts empty strings. A source retrieval failure can therefore become empty cloud files. Separately, the database test action limits input/output to 260 characters without explaining that limit in its success message.

**Automated evidence**

test_source_fetch_failure_is_returned_as_empty_test_pair injects a failed source request and confirms empty returned values. test_empty_pair_is_accepted_by_storage_validation confirms that a temporary local adapter writes two zero-byte files. The long-input test confirms database truncation. No real source outage was induced and no bad fixtures were uploaded to the live Drive folder.

**Impact**

An operator can believe the problem is ready while tests are missing or empty. A downstream consumer treating database text as full tests can also run shortened input. Missing cases reduce judging coverage and may remain unnoticed behind the success banner.

**Recommended improvement**

Represent each source fetch as an explicit result tied to its original test index. Stop publication when required content cannot be retrieved, while allowing legitimate empty content under an explicit rule. Validate against the expected source manifest and show expected, saved and failed counts.

If database text is intentionally a preview, label and model it as a preview linked to the full artifact. Preserve complete bytes in storage and record checksums and verification status.

**Priority rationale**

This ranks first because the initial migration can silently produce an unusable or weaker test suite, directly affecting the tool's main purpose. P2 concerns later source changes. P3 improves recovery, but better progress alone cannot make incomplete data correct.

### P2 — Remigration leaves old tests and files active

**Severity — High**

**Problem and evidence**

The SampleTestCase and ProblemTestCase loops update rows by list position and append new rows. Neither removes surplus rows after the source suite shrinks. Original source test indices are not persisted as stable row keys.

The current upload_pairs loop overwrites filenames for the new list without reconciling the whole destination folder. GoogleDriveStore creates or updates requested items and leaves other files untouched.

**Automated evidence**

test_shrinking_twenty_tests_to_twelve_leaves_eight_old_rows migrates 20 cases, supplies a fresh 12-case snapshot and repeats both database actions. Problem.test_case_count becomes 12, while 20 ProblemTestCase rows remain.

test_shrinking_upload_leaves_unreferenced_files uploads 20 local pairs and then 12. Forty files remain, including 20.a. Equivalent Drive retention follows from the shared upload loop and adapter code. The live Drive folder was not used for a shrink experiment.

**Impact**

A setter's removal of an invalid test does not reliably reach the destination. Consumers reading the reported count, database rows or cloud directory can obtain different suites. Old samples can remain visible after upstream removal.

**Recommended improvement**

Model each migration as a complete source snapshot with a revision and test manifest. Stage and verify a replacement, then activate it. Reconcile removed rows and files only after the replacement succeeds, retaining a recoverable previous revision.

Persist source test index and testset identity. Define how deletion, reordering and incomplete fetches affect synchronization.

**Priority rationale**

This ranks second because create/update behavior needs to remain correct as problems evolve, and stale tests can affect judging. P1 precedes it because incomplete first imports affect the initial workflow. P3 follows because visibility is most useful when stored datasets can be trusted.

### P3 — Migration progress and recovery are unreliable

**Severity — High**

**Problem and evidence**

The browser submits synchronous forms to index. Initial metadata loads are now fast, while full-content downloads and migration still use a loading overlay without per-file progress. There is no durable operation ID, stage-by-stage progress, history or retry-from-failed-stage action.

The storage action writes files before refreshing the display from Polygon. The exception handler at problems/views.py says that all changes were rolled back. Cloud writes may already have completed, and successful context flags are not explicitly removed before rendering an error.

**Automated evidence**

test_display_error_after_storage_write_reports_rollback_without_undo simulates a completed external upload and then fails get_problem_info during refresh. The response reports rollback while the simulated external write remains. This is failure injection, not a live cloud failure.

**Impact**

After an interruption, users cannot confidently choose between retrying, inspecting files or restarting. Repeated work consumes time and API calls. The rollback message can conceal partial completion.

**Recommended improvement**

Persist and display separate results for fetch, metadata save, test save, upload and verification. Show counts, an operation ID and a folder/verification link. Report partial completion accurately and support a safe retry using the same source revision.

Move lengthy work to a background job with progress that survives reloads. A failed display refresh should not be presented as an undone migration.

**Priority rationale**

This ranks third because it supports diagnosis and recovery after core operations fail. P1 and P2 determine dataset correctness more directly. This issue nevertheless matters for dependable day-to-day use.

## Backend code issues

### C1 — SQL transactions and external side effects share an unsafe completion boundary

**Severity — High**

**Problem and evidence**

index opens transaction.atomic at problems/views.py and keeps it open through statement and per-test requests, uploads, optional compilation and display refresh. Additional remote solution calls for an existing problem occur before the block.

SQL rollback affects database writes, but cache writes and uploads do not participate in that transaction. There is no persistent operation state or recovery workflow for partial external completion. The storage abstraction propagates many errors but cannot make those writes transactional.

The failure-injection test in P3 demonstrates the mismatch between the rollback claim and external state.

**Impact**

Maintainers cannot reason about migration as one atomic operation. New providers or retries can repeat work or leave mixed state. Network operations extend database transaction duration, and error handling cannot accurately summarize completion.

**Recommended improvement**

Separate source acquisition, validation, short database transactions and publication. Persist intended and completed stages in an operation record. Write artifacts to revision-specific staging, verify them and activate a manifest when required stages succeed.

Make retries idempotent for the operation and revision. Preserve accurate partial state after failure and define recovery explicitly.

**Priority rationale**

This ranks first because it governs failures across every dependency and provider. Extracting smaller functions alone would preserve the same unsafe lifecycle. C2 should organize code around corrected boundaries, and C3 should provide dependable source/cache contracts.

### C2 — Migration rules are concentrated in one large request handler

**Severity — High**

**Problem and evidence**

problems/views.py:index handles action selection, source acquisition, statement mapping, previews, metadata mapping, tag replacement, sample updates, general test updates, solution selection and provider invocation.

It selects actions through independent flags, duplicates test acquisition and solution-selection code, and contains similar positional update loops with different content policies. PolygonAPI also combines request signing, cache access, compilation and storage orchestration. upload_custom_checker repeats logic for configured and temporary directories.

**Impact**

A change to shared fetch logic can affect every migration action. Isolated tests must prepare unrelated dependencies. A background worker or separate API would need to reuse web-view internals or duplicate business rules.

**Recommended improvement**

Keep the view responsible for validating one action, calling a service and rendering a result. Extract source snapshots, persistence, reconciliation and publication into services with explicit inputs and outputs. Reuse mapping and solution-selection helpers.

Separate Polygon transport, cache access and checker compilation. Preserve the existing storage interface and test each component independently.

**Priority rationale**

This ranks second because clearer ownership makes extension and testing substantially safer. C1 has the more immediate cross-system correctness impact. C3 is narrower and can be addressed within extracted components.

### C3 — Cache and API helpers have inconsistent identity and failure contracts

**Severity — Medium**

**Problem and evidence**

Cache reads and writes at polygon_api.py use polygon_migration_test_cases_{polygon_id}. The storage action passes the database ID to delete_problem_test_case_cache at :705, which targets oj_dev_with_redis_storage_test_cases_{db_problem_id}*. In local mode that invalidator returns without clearing polygon:{polygon_id}.

The Redis reader also returns available cases when individual keys are missing. The caller treats that list as a cache hit without a completeness check or revision.

API helpers mix exceptions with empty lists, empty dictionaries, empty pairs and human-readable error strings. get_test_cases turns a request failure into an empty list, while get_all_test_cases substitutes empty payloads.

**Impact**

Developers cannot assume invalidation targets the snapshot subsequently read or that a returned collection is complete. Source changes can remain hidden for the cache TTL. Callers need to interpret undocumented sentinel values to detect failures.

**Recommended improvement**

Use one key builder based on source problem ID, testset and source revision. Cache a complete snapshot with expected count and reject incomplete snapshots. Share read/write/invalidation identity across both implementations.

Use typed results or explicit exception classes for authentication, transport, missing content and incomplete tests. Keep user-facing messages in the presentation layer and test expiry, invalidation and missing entries.

**Priority rationale**

This ranks third because its scope is narrower than the full lifecycle and ownership of migration rules. Its freshness and completeness guarantees remain important foundations for the two higher-ranked changes.

## Edge case analysis

### Q1 — Zero sample tests and 15 regular tests

For Create/Update problem in Database, a new Problem is saved with test_case_count=15. The sample list is empty, so no SampleTestCase rows are created. That action does not populate ProblemTestCase.

After the problem exists, Migrate Test Description to Database considers all 15 regular cases. With complete nonempty input/output values, it creates 15 ProblemTestCase rows with is_sample=False, subject to the 260-character limit.

The cloud flow does not filter by is_sample and would upload 15 pairs if source retrieval succeeds. That conclusion comes from code reading, not a live 15-pair upload.

**Tested evidence**

test_zero_samples_preserves_fifteen_regular_tests_in_test_case_action confirms both database stages using mocked Polygon responses. After metadata migration there are zero sample and general test rows. After the second action there are 15 general rows.

For an existing problem with old samples, an empty new sample list leaves those rows untouched. This variant follows from reading the update loop.

### Q2 — Twenty migrated tests shrink to 12

Assuming a fresh 12-case snapshot, metadata migration updates the reported count to 12. The test-case action updates the first 12 positional rows but leaves rows 13 through 20, so 20 general rows remain. The sample loop has the same surplus-row problem if samples are removed.

In the current storage implementation, uploading 12 pairs overwrites filenames 01 through 12 and their answers. It leaves 13 through 20 and their answers. A folder can therefore still contain 40 files.

There is also a cache qualification. Before expiry, migration may use the old cached 20-case snapshot because the invalidation method does not target the keys read by the flow. A newly retrieved metadata count can disagree with cached test payloads.

**Tested evidence**

test_shrinking_twenty_tests_to_twelve_leaves_eight_old_rows verifies the database result with fresh mocked source data. test_shrinking_upload_leaves_unreferenced_files verifies the common upload loop with temporary local files. The Drive and cache qualifications are based on code reading.

This describes the modified adapters. The starter Azure-specific implementation attempted to empty the problem prefix before uploading and therefore had a different replacement strategy.

### Q3 — Two distinct Polygon problems have the title Two Sum

For Create/Update problem in Database, the first gets slug two-sum. The second is looked up by its different polygon_id and goes through the create path. slugify produces two-sum again, but Problem.slug is unique.

The second create raises an integrity error. Its database transaction is rolled back, the original row remains, and the second problem is not created or merged. The view returns an HTML error with HTTP 200. Exact database error wording varies by backend.

**Tested evidence**

test_identical_titles_fail_on_unique_slug_for_second_polygon_id verifies the collision in SQLite with mocked sources. Only the first row remains.

A stable source-ID-based slug or a collision suffix would allow separate problems to share a display title.

### Q4 — Data discarded by Migrate Test Cases to DB

The test-case action applies rstrip and stores only [:260] of each input/output string. It discards trailing whitespace and every remaining character beyond position 260. The slice counts Python characters, despite a source comment describing bytes.

It skips a pair when either stripped value is empty. description and is_sample are retained, but original Polygon test index and manual metadata are not persisted on ProblemTestCase. A sequential order is stored instead.

Large tests cannot be reconstructed from a shortened prefix. Prefixes can be syntactically incomplete, and whitespace-sensitive comparisons can change after stripping. Consumers should not assume these fields are exact judging artifacts. Losing source identity also complicates future reconciliation.

Full payloads remain available in the source/cache and are used directly by the storage action. Cloud files are not reconstructed from the truncated database fields.

**Tested evidence**

test_test_case_action_keeps_260_characters_and_discards_trailing_space supplies 300 repeated non-ASCII characters plus trailing whitespace. The database stores 260 characters occupying 520 UTF-8 bytes. The output is shortened to 260 characters, description is preserved, and the source fixture stays intact.

## Reproduction and limitations

From the directory containing manage.py, run the following commands.

~~~powershell
..\.venv\Scripts\python.exe manage.py test problems.test_migration_behavior
..\.venv\Scripts\python.exe manage.py test problems
~~~

Ten behavior tests and the complete 25-test suite passed. Nine statement/request tests cover direct statement loading, preview bounds and request deduplication. These are assistant-run automated checks with controlled fixtures. They do not establish candidate authorship or personal exploration.

The assertions intentionally describe current defects. They are characterization tests for review, not requirements to preserve defects after a fix. Direct statements remove the package-download bottleneck. Metadata-first previews remove bulk test downloads from initial page loading. Explicit sample/full-content actions preserve access to every test, and only full snapshots are cached. Connection reuse and per-action read memoization reduce repeated network work. It does not implement the broader data-integrity, reconciliation or durable-operation recommendations above.
