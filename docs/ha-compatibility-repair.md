# Legacy charging: Home Assistant state-change API repair

Tracking issue: <https://github.com/jonmunson/foxess_em/issues/3>.

## Scope

Home Assistant 2026.12.2 no longer exports `async_track_state_change`.
The legacy charge controller now registers `async_track_state_change_event`
and reads the new state from the event payload. The target, strict two-point
hysteresis, 100% balancing exception and current tapering rules are unchanged.
Entity removal, unavailable/unknown, non-numeric, non-finite and out-of-range
battery percentages are ignored without issuing charging commands.

This repair is based on `main`. It does not merge, edit or enable the Enhanced
shadow feature in PR #2. Once reviewed, the fix must also be incorporated into
any Enhanced branch that is to be deployed; installing the old tagged release
instead will not repair its obsolete callback.

No configuration migration, charging-period change, inverter register change,
energy statistic rename, release or live deployment is included. Restoring the
integration later also restores its pre-existing control actions: deployment
needs its own approval and a check of schedules and startup side effects.

## Reproduce and test

Use an isolated Python 3.14 environment (outside any running HA instance):

```bash
python3.14 -m venv venv
venv/bin/python -m pip install \
  homeassistant==2026.12.2 'pymodbus>=3.0.0,<4' pandas async-timeout \
  pytest pytest-asyncio pytest-cov
venv/bin/python -m pytest -q -o addopts= \
  -o asyncio_default_fixture_loop_scope=function
```

`async-timeout` is required by the existing legacy Solcast code, rather than by
the callback repair. Installing it into the disposable test environment does
not change the integration's dependency declarations.

Before the repair, collecting `tests/test_charge_service.py` against this HA
version raises the same removed-helper `ImportError`. With the repair, the
regressions instantiate HA itself and deliver state changes through its real
state machine/event bus, with a recording mock transport and network access
blocked. They check targets, hysteresis, balancing, current tapering, invalid
measurements, recovery, entity filtering and stop/unload cleanup. No live
Home Assistant or inverter credentials are used.

The functional test command above disables pytest's inherited `addopts`.
`setup.cfg` still contains the pre-existing
whole-project 100% coverage requirement. The standard `python -m pytest -q`
command therefore currently fails its coverage threshold despite passing all
functional tests; this repair does not silently reduce that policy. Full
integration setup and live charging verification remain separate from these
regressions.

The repository's existing CI validates linting, HACS and Hassfest; it does not
run these functional tests. A proposed new test workflow could not be published
with the current GitHub credential because it lacks the `workflow` scope.
This PR deliberately does not broaden that credential's permissions. Reviewers
can run the documented command locally; automating it is a separate follow-up.
