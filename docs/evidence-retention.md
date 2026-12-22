# FoxESS Enhanced evidence retention

`scripts/capture_ha_evidence.py` uses only GET requests for `/api/states` and `/api/history/period/…`. It does not call services, change configuration, or control an inverter. Cross-origin redirects are rejected. Credentials come from environment `HASS_URL`/`HASS_TOKEN` or `~/.hermes/.env`, never timer files.

## Data and interpretation

- Snapshots capture the actual five `sensor.foxess_enhanced_*` sensors plus eleven legacy/context entities. Missing required Enhanced sensors, malformed responses and request errors are recorded and cause nonzero exit. Missing optional context sensors are explicit.
- Full attributes and original timestamps are preserved. Acquisition is separate from HA `last_updated`, legacy `sensor.last_update.state`, and controller `evaluation_timestamp`.
- Controller freshness is `unknown` until the timestamp-producing repair is deployed. Classification distinguishes recent (within 45 minutes), stale, malformed and future timestamps. This classifies evaluation completion, not every input. A healthy collector exit proves collection succeeded, not that the controller or inputs were healthy.
- Default snapshot-only mode (`--history-days 0`) avoids downloading repeated history every five minutes. A daily archive requests ten days with full attributes. HA may synthesize an opening state at the requested start: that is not proof real Recorder history extends that far. Preserve gaps; held states do not establish continuously verified operation.
- Private storage defaults to `~/.local/state/foxess-enhanced-evidence/`: directory mode 700, files atomically published at mode 600, unique filenames. Raw household data stays outside Git.
- Retention defaults to 45 days (hard minimum 14). Cleanup touches only timestamped `capture-*.json` files in the selected directory. Never reduce retention during a review. Archive and snapshot directories are separate.

## Run and verify

```sh
python3 scripts/capture_ha_evidence.py --history-days 0
python3 scripts/capture_ha_evidence.py --history-days 10 \
  --output-dir ~/.local/state/foxess-enhanced-evidence/archive
```

Review `errors`, `freshness`, `captured_at`, source timestamps, and missing markers. Check collector service status separately. Collection failures are saved when possible; abrupt host/process failures appear as missing acquisitions and must not be interpolated away.

See [timer operations](evidence-capture-timers.md). A prospective repaired-code review begins only after HA deployment and live timestamp/log verification. Pre-fix history is baseline evidence, not proof of repair.
