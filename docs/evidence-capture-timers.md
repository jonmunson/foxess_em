# Evidence capture timers

The reviewed units in `scripts/systemd/` are templates, **not automatically installed**. Install/enable only with approval. They use the current checkout, GET-only collector, mode-0077 umask and 45-day retention, with no credentials in unit files:

- `foxess-enhanced-evidence-snapshot.timer`: every five minutes, snapshot-only.
- `foxess-enhanced-evidence-archive.timer`: daily 03:17 in the host timezone, bounded ten-day history, separate `archive/` directory.
- `Persistent=true`: collect after a missed calendar activation; this cannot reconstruct missing snapshots.

After approval:

```sh
install -m 0644 scripts/systemd/foxess-enhanced-evidence-* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now foxess-enhanced-evidence-snapshot.timer foxess-enhanced-evidence-archive.timer
systemctl --user start foxess-enhanced-evidence-snapshot.service foxess-enhanced-evidence-archive.service
systemctl --user list-timers 'foxess-enhanced-evidence-*'
systemctl --user show foxess-enhanced-evidence-snapshot.service foxess-enhanced-evidence-archive.service -p Result -p ExecMainStatus
```

Verify exact saved files contain all five required Enhanced states, no collection errors, expected private permissions, and explicit freshness metadata. A successful service exit means collection worked; it does not prove fresh HA inputs or a healthy planner. Check acquisition gaps and journal failures independently. Units run as the user, so host/user-manager availability remains an external dependency.

To pause without removing evidence:

```sh
systemctl --user disable --now foxess-enhanced-evidence-snapshot.timer foxess-enhanced-evidence-archive.timer
```

No HA recorder configuration or inverter settings are changed by these units.
