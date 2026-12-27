# Home Assistant compatibility watchdog — specification and handoff

Specification: <https://github.com/jonmunson/foxess_em/issues/12>

## Status (2026-12-27)

**Implemented and locally exercised; NOT activated on GitHub and NOT green.**
No runtime integration files, release, live Home Assistant settings or inverter
state are changed by this maintenance branch. Leave the issue/PR open for review.

Base: `215305f1e6943a667bfa5831d287a06a69fc4bf3` (`main`, v1.10.4).
Branch: `maintenance/ha-compatibility-watchdog`.
Local worktree: `/home/hermes/workspaces/jon/foxess_em_watchdog`.
The PR/issue comments identify the immutable implementation commit.

## Design

- Weekly, PR and manual tests on standard GitHub-hosted Linux runners.
- Query PyPI for the newest non-yanked stable HA release, independent of the
  resolver's interpreter. Select a published prerelease **newer than stable**
  or explicitly record `no-preview`; an old beta is not an upcoming release.
- Derive the Python minor series from `Requires-Python`. `setup-python` selects
  its latest patch, and pip enforces the exact requirement. Unknown/incompatible
  metadata fails resolution; it never silently chooses an older HA.
- Each available lane creates a venv and installs exact HA plus development
  requirements. Capture venv/install logs, dependency freeze, pytest log, JUnit
  and JSON result. Timeout/setup/install/missing-artifact failures are not passes.
- Stable failures gate the stable job; preview failures are advisory but still
  appear in artifacts and the tracker issue.
- Only scheduled/manual runs on the default branch may reconcile the single
  marker-tagged watchdog issue. PR jobs have no issue-write token and do not use
  `pull_request_target`. The separate reporter checks out the trusted default
  branch and treats downloaded artifacts as data. It verifies issue writes.
- One marker issue is updated, duplicate marker issues are consolidated, and
  recovery closes only marked issues after stable and preview both pass (an
  explicitly absent preview is acceptable). Missing results prevent recovery.
- Credentials are not persisted by checkout; no HA/LAN/model secrets are needed.
  Seven-day artifact retention, bounded jobs, serialized runs per ref, no paid
  runners, no automatic repair/merge/release/deployment.
- Existing Dependabot configuration already covers Actions and root pip
  requirements; it is preserved, not replaced. New requirements are dev-only.

## Test boundary — do not overclaim

The focused new tests use real `HomeAssistant`, controller, service-registry,
forecast-model and state objects. External client/session construction is mocked.
Platform forwarding/unloading is mocked, HA_STARTED is not fired, and recorder
history acquisition is not booted. These are **not** full HA end-to-end startup,
entity-registry persistence or restart tests. Expanding that harness remains an
unchecked acceptance criterion; do not label it complete.

The existing charge tests exercise HA's real event bus and the target/hysteresis,
invalid-state and callback cleanup paths. Existing transport tests check Modbus
call compatibility with controlled transports. All tests run under pytest-socket
with external sockets disabled and Unix sockets allowed. A test proves that the
network guard actually rejects an external socket.

Cache tests restore synthetic forecast records through the real forecast model,
preserve the original cache timestamp, repeat loading, and assert no forecast
fetch. This is not a physical inverter test or a newly downloaded Solcast forecast.

## Reproduce on a machine with sufficient disk

Use the Python minor required by the selected release. The resolver itself needs
`packaging`; install it in a development environment, not a live HA environment.

```bash
python -m pip install 'packaging>=24'
python scripts/compatibility/watchdog.py resolve --output matrix.json
# Use matrix.include stable Python in a fresh environment, then:
python scripts/compatibility/watchdog.py run \
  --lane stable --release <EXACT_VERSION_FROM_MATRIX> --output-dir artifacts/stable
```

The `run` command installs HA in `artifacts/.venv-stable` and invokes:

```bash
<lane-venv>/bin/python -m pytest -c pytest-compat.ini \
  --junitxml <absolute-output-directory>/junit.xml
```

To run already-installed dependencies directly:

```bash
python -m pytest -c pytest-compat.ini
# Runner/reporter unit tests alone (offline):
python -m pytest -c pytest-compat.ini tests/test_watchdog.py
```

`pytest-compat.ini` is an explicitly named **functional** gate. The legacy
`setup.cfg` whole-project 100% coverage requirement is unchanged and unmet; this
separate command is not evidence that coverage passes.

Do not invoke `scripts/compatibility/report.py` casually: its CLI mutates GitHub
issues when given credentials. Its unit tests mock GitHub writes and are safe.

## Measured results and failures

Actual local execution used Python **3.14.5**, HA **2026.12.2**, pytest **9.2.0**,
pytest-asyncio **1.5.0**, pandas **3.1.2**, PyModbus **3.17.0**, packaging **26.4**,
and pytest-socket **0.8.1** (installed in a task-only target directory).

Full functional run: **80 passed, 2 failed**:
- Existing tests: **50 passed**.
- Resolver/runner/reporter/workflow-structure unit tests: **27 passed**.
- New focused integration tests: **3 passed, 2 failed**.

The two honest baseline failures are:
1. `test_sparse_options_preserve_required_settings`: current setup replaces full
   data with partial options and raises `TypeError` parsing the missing end time.
   It also checks options actually override the effective time and any persisted
   data retains required settings. No xfail/skip is used.
2. `test_unload_removes_control_services`: current unload leaves
   `foxess_em.start_force_charge_now` registered after its controller is removed.

Sensitivity proof: temporarily overlaying options on full data and unregistering
services in the isolated worktree made all **5 focused tests pass**. Those
experimental runtime edits were then removed; the complete run again returned
**80 passed / 2 failed**. `git diff --exit-code -- custom_components` confirms
no runtime changes remain. These proof edits are not proposed production fixes
(e.g. multi-entry service ownership needs proper consideration).

Actual PyPI resolution selected **HA 2026.12.3**, `Requires-Python >=3.14.2`,
Python lane **3.14**, and **no newer preview**. The latest release was resolved,
**not installed/tested**. Fresh installation failed with `No space left on device`
while preparing dependencies; the local filesystem had only about 3 MB free.
No broad cache deletion, cleanup or shared-environment modification was attempted.

Local fallback command (this host only):

```bash
PYTHONPATH=/home/hermes/.hermes/cache/scratch/foxess-watchdog-test-deps:. \
/home/hermes/workspaces/jon/foxess_em_main_consolidation/.venv/bin/python \
  -m pytest -c pytest-compat.ini \
  --junitxml=/home/hermes/.hermes/cache/scratch/foxess-watchdog-baseline.xml
```

Evidence XML:
- `/home/hermes/.hermes/cache/scratch/foxess-watchdog-baseline.xml`
- `/home/hermes/.hermes/cache/scratch/foxess-watchdog-proof-green.xml`
- Resolver: `/home/hermes/.hermes/cache/scratch/foxess-watchdog-matrix.json`

Scratch files are ephemeral; this document and issue comments preserve the
commands, exact outcomes and root causes independently of them.

## Activation blocker and steps

The current OAuth credential lacks GitHub `workflow` scope. The existing SSH key
also did not authenticate. Permissions have not been broadened. The workflow is
published as a reviewable **inactive template**:

`docs/workflows/ha-compatibility-watchdog.yml`

After explicit authorization and with a workflow-capable credential (or owner UI):

```bash
git mv docs/workflows/ha-compatibility-watchdog.yml .github/workflows/compatibility.yml
# Review, commit and push to this PR; do not merge automatically.
```

The structural test accepts the active path after that move. Obtain review and
run hosted PR checks. Weekly/manual workflows require the workflow on the
default branch; scheduled Actions may also require the owner to enable Actions
in a fork. Do not change repository settings or merge without approval.

YAML parsing/security-structure tests pass locally. Full actionlint validation,
hosted stable execution and end-to-end issue publishing have **not** been verified.
The reporter's create/update/recovery decisions, duplicate handling, bad/missing
artifacts, JUnit extraction and write-readback paths are exercised offline.

## Next-session checklist

1. Read issue #12 and the linked PR/thread, not just this document's snapshot.
2. Preserve unrelated worktrees and recheck current base/head; no live HA access.
3. Resolve workflow publication authorization and disk capacity without silently
   widening credentials or deleting unrelated data. Test in fresh environments.
4. Extend full HA startup/entity-registry/restart coverage beyond the explicitly
   mocked platform boundary; classify harness failures separately.
5. Reproduce the two runtime defects. Propose separately scoped reviewed fixes;
   do not skip them, weaken assertions, or ship the temporary proof edits blindly.
6. Activate/validate the workflow, verify hosted checks and a default-branch
   reporter run when approved; record exact URLs and versions.
7. Update issue acceptance boxes with actual evidence. Leave unverified boxes
   unchecked. No merge/release/live deployment is implied by this task.
