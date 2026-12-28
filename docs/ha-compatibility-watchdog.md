# Home Assistant compatibility watchdog — specification and handoff

Specification: <https://github.com/jonmunson/foxess_em/issues/12>

## Status (updated 2026-12-28)

**Implemented and locally exercised; NOT activated on GitHub and NOT green.**
No runtime integration files, release, live Home Assistant settings or inverter
state are changed by this maintenance branch. Leave the issue/PR open for review.

Base: `215305f1e6943a667bfa5831d287a06a69fc4bf3` (`main`, v1.10.4).
Branch: `maintenance/ha-compatibility-watchdog`.
Local worktree: `/home/hermes/workspaces/jon/foxess_em_watchdog`.
The PR/issue comments identify the immutable implementation commit.

### Latest verified checkpoint

- **HA 2026.12.2: 86 passed / 2 failed**; **HA 2026.12.3: 86 passed / 2 failed**.
  Both full functional runs used Python 3.14.5 and `-c pytest-compat.ini`.
  Breakdown per version: 50 existing passes, 31 watchdog unit passes, and
  5 compatibility passes / 2 failures. No skips or expected failures were added.
- The two remaining failures are now separately specified as #14 (sparse options
  discard required configuration) and #15 (services survive controller unload).
  They are runtime defects, not new harness failures. Runtime fixes remain outside
  this maintenance PR.
- Real managed entry setup, all four platform forwards, HA startup, controller
  acquisition, service dispatch to the mocked inverter, reload and unload pass.
  Registry IDs survive reload; unload permits HA's normal unavailable/restored
  registry placeholders rather than incorrectly requiring every state to vanish.
- A second HA instance reads the first instance's actual temporary `.storage`
  files. Config entry data, registry IDs, the persistent Disable Auto Charge
  switch, and the existing legacy-ID forecast cache survive shutdown/restart.
  The test verifies the on-disk restore records and exposed forecast attributes,
  including the original timestamp, and proves no second forecast fetch occurs.
- **actionlint 1.7.12 passes** against the inactive workflow template. The binary
  was downloaded from the official release and its SHA-256 checksum verified.
- Reporter tests now reject oversized/non-UTF-8 result files, oversized JUnit,
  malformed issue rows and Markdown fence/status injection. JSON limit is 8 KiB;
  JUnit limit is 2 MiB. Failure excerpts stop after five entries.

Latest HA testing used the complete official 2026.12.3 wheel as a task-local
`PYTHONPATH` overlay on the existing isolated 2026.12.2 test environment. All **52
applicable Requires-Dist entries** were checked against installed distributions
and matched. This is actual latest-version execution, **not** a clean dependency
installation and **not** hosted CI. The shared environment was not modified.
The wheel SHA-256 was
`6c9b658bf847d2cc667052f1cb2009389d2e1892a47cacf60ff1653b06aec28a`.
The host retained at least 1 GiB available throughout this bounded test.

Reproduction on this host while the temporary overlay exists:

```bash
PYTHONPATH=/home/hermes/.hermes/cache/scratch/foxess-watchdog-latest/overlay:/home/hermes/.hermes/cache/scratch/foxess-watchdog-test-deps:. \
/home/hermes/workspaces/jon/foxess_em_main_consolidation/.venv/bin/python \
  -m pytest -c pytest-compat.ini --disable-warnings --tb=short
```

Temporary evidence directory: `/home/hermes/.hermes/cache/scratch/foxess-watchdog-latest`.
`final-ha2026.12.2.{log,xml}` and `final-ha2026.12.3.{log,xml}` contain the final
runs; dependency/interpreter/checksum metadata is alongside them. Scratch is
ephemeral and the large overlay is removed after verification to restore disk
headroom. For durable reproduction elsewhere, use the fresh-environment runner
below with the exact published HA release. Do not rely on scratch surviving.

Remaining limits: HTTP serving is mocked (calendar view registration only),
Solcast acquisition and recorder history-query results are synthetic, and these
tests do not cover a physical inverter, user dashboards, host/process reboot or
all multi-entry ownership cases. Restart cache coverage models an existing
installation's legacy `sensor.foxess_em_forecast` ID; fresh installations whose
IDs differ from that hard-coded lookup need separate coverage. The workflow is
still inactive, reporter remote writes are not hosted/end-to-end verified, and
the inherited whole-project 100% coverage gate remains unmet and unchanged.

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

The original focused tests use real `HomeAssistant`, controller, service-registry,
forecast-model and state objects. External client/session construction is mocked.
Platform forwarding/unloading is mocked, HA_STARTED is not fired, and recorder
history acquisition is not booted. These original tests alone do **not** establish
full HA end-to-end startup, entity-registry persistence or restart behavior.
The two managed lifecycle/restart tests described in the latest checkpoint now
cross this platform/startup/storage boundary; their
remaining HTTP/acquisition/multi-entry limits are still explicit.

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

## Initial measured results and failures (2026-12-27; historical)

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

YAML parsing/security-structure tests and full actionlint validation pass locally.
Hosted stable execution and end-to-end issue publishing have **not** been verified.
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
