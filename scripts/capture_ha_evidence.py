#!/usr/bin/env python3
"""Capture read-only Home Assistant FoxESS evidence."""

from __future__ import annotations
import argparse, datetime as dt, json, os, stat, tempfile, uuid, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from typing import Any, Callable

ENHANCED_ENTITIES = (
    "sensor.foxess_enhanced_enhanced_target",
    "sensor.foxess_enhanced_charge_required",
    "sensor.foxess_enhanced_reserve",
    "sensor.foxess_enhanced_status",
    "sensor.foxess_enhanced_legacy_delta",
)
ENTITIES = ENHANCED_ENTITIES + (
    "sensor.capacity_charge_needed",
    "sensor.forecast_tomorrow",
    "sensor.load_peak",
    "sensor.battery_soc",
    "sensor.bms_kwh_remaining",
    "sensor.last_update",
    "sensor.solar_energy_today",
    "sensor.grid_consumption_energy_today",
    "sensor.feed_in_energy_today",
    "select.work_mode",
    "switch.disable_auto_charge",
)


def load_dotenv(path: Path) -> dict[str, str]:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("\"'")
    return out


def config() -> tuple[str | None, str | None]:
    d = load_dotenv(Path.home() / ".hermes" / ".env")
    return os.environ.get("HASS_URL") or d.get("HASS_URL"), os.environ.get(
        "HASS_TOKEN"
    ) or d.get("HASS_TOKEN")


def _base(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    if (
        p.scheme not in ("http", "https")
        or p.username
        or p.password
        or p.query
        or p.fragment
        or not p.netloc
        or p.path not in ("", "/")
    ):
        raise ValueError(
            "HASS_URL must be an HTTP(S) origin without credentials, query, or fragment"
        )
    return url.rstrip("/")


class SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, origin: str):
        self.origin = urllib.parse.urlsplit(origin)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if (target.scheme, target.netloc) != (self.origin.scheme, self.origin.netloc):
            raise ValueError("redirect outside configured Home Assistant origin")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get_json(url: str, token: str, timeout: float = 20) -> Any:
    p = urllib.parse.urlsplit(url)
    origin = f"{p.scheme}://{p.netloc}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    with urllib.request.build_opener(SameOriginRedirect(origin)).open(
        req, timeout=timeout
    ) as response:
        return json.load(response)


def _error(exc: Exception) -> dict[str, str]:
    if isinstance(exc, urllib.error.HTTPError):
        return {"error": "http", "status": str(exc.code), "detail": str(exc.reason)}
    return {"error": "request", "detail": type(exc).__name__}


def capture(
    base_url: str,
    token: str,
    now: dt.datetime | None = None,
    history_days: int = 0,
    getter: Callable[[str, str], Any] = get_json,
) -> dict[str, Any]:
    base = _base(base_url)
    captured = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    if not 0 <= history_days <= 30:
        raise ValueError("history_days must be between 0 and 30")
    result = {
        "captured_at": captured.isoformat(),
        "read_only": True,
        "entity_ids": list(ENTITIES),
        "states": {},
        "history": {},
        "errors": [],
    }
    try:
        all_states = getter(f"{base}/api/states", token)
        if not isinstance(all_states, list):
            raise ValueError("/api/states returned non-list JSON")
        by_id = {
            x.get("entity_id"): x
            for x in all_states
            if isinstance(x, dict) and isinstance(x.get("entity_id"), str)
        }
    except Exception as exc:
        result["states_error"] = _error(exc)
        result["errors"].append("states")
        by_id = {}
    for entity_id in ENTITIES:
        result["states"][entity_id] = by_id.get(entity_id, {"missing": True})
    if history_days:
        query_base = {
            "filter_entity_id": ",".join(ENTITIES),
            "end_time": captured.isoformat(),
        }
        try:
            result["history"] = getter(
                f"{base}/api/history/period/{(captured-dt.timedelta(days=history_days)).isoformat()}?{urllib.parse.urlencode(query_base)}",
                token,
            )
            if not isinstance(result["history"], list) or any(
                not isinstance(group, list)
                or any(not isinstance(row, dict) for row in group)
                for group in result["history"]
            ):
                raise ValueError("history returned malformed JSON structure")
        except Exception as exc:
            result["history_error"] = _error(exc)
            result["errors"].append("history")
    missing = [e for e in ENHANCED_ENTITIES if result["states"][e].get("missing")]
    if missing:
        result["errors"].append("missing_required:" + ",".join(missing))
    last = result["states"].get("sensor.last_update", {})
    result["freshness"] = {
        "sensor_last_update_value": last.get("state"),
        "sensor_last_update_last_updated": last.get("last_updated"),
        "capture_timestamp": result["captured_at"],
    }
    status_attrs = (
        result["states"].get("sensor.foxess_enhanced_status", {}).get("attributes", {})
    )
    if not isinstance(status_attrs, dict):
        status_attrs = {}
    evaluation = next(
        (
            status_attrs.get(key)
            for key in (
                "evaluation_timestamp",
                "controller_evaluation_at",
                "last_evaluated_at",
                "evaluated_at",
            )
            if status_attrs.get(key)
        ),
        None,
    )
    result["freshness"]["controller_evaluation_timestamp"] = evaluation
    result["freshness"]["controller_evaluation"] = timestamp_freshness(
        evaluation, captured
    )
    result["freshness"]["legacy_update"] = timestamp_freshness(
        last.get("state"), captured
    )
    result["freshness"][
        "note"
    ] = "Evaluation completion does not prove that every input was recently measured."
    return result


def timestamp_freshness(
    value: Any, captured: dt.datetime, max_age_seconds: int = 2700
) -> dict[str, Any]:
    if value is None:
        return {"status": "unknown"}
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return {"status": "invalid_timestamp"}
        age = (captured - stamp).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return {"status": "invalid_timestamp"}
    status = (
        "future_timestamp"
        if age < -60
        else "stale" if age > max_age_seconds else "recent"
    )
    return {"status": status, "age_seconds": age, "max_age_seconds": max_age_seconds}


def write_capture(
    result: dict[str, Any],
    output_dir: Path,
    retention_days: int = 45,
    now: dt.datetime | None = None,
) -> Path:
    if retention_days < 14:
        raise ValueError("retention_days must be at least 14")
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(output_dir, stat.S_IRWXU)
    stamp = dt.datetime.fromisoformat(result["captured_at"]).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )
    path = output_dir / f"capture-{stamp}-{uuid.uuid4().hex[:8]}.json"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=output_dir, prefix=".capture-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), 0o600)
            json.dump(result, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    cutoff = (now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(
        days=retention_days
    )
    for old in output_dir.glob("capture-*.json"):
        if old == path:
            continue
        stamp_text = old.stem[8:].split("-", 1)[0]
        timestamp = None
        for fmt in ("%Y%m%dT%H%M%S%fZ", "%Y%m%dT%H%M%SZ"):
            try:
                timestamp = dt.datetime.strptime(stamp_text, fmt).replace(
                    tzinfo=dt.timezone.utc
                )
                break
            except ValueError:
                continue
        if timestamp is None:
            continue
        if timestamp < cutoff:
            old.unlink()
    return path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--output-dir",
        type=Path,
        default=Path.home() / ".local/state/foxess-enhanced-evidence",
    )
    p.add_argument("--history-days", type=int, default=0)
    p.add_argument("--retention-days", type=int, default=45)
    a = p.parse_args()
    base, token = config()
    if not base or not token:
        print("HASS_URL and HASS_TOKEN are required")
        return 2
    try:
        result = capture(base, token, history_days=a.history_days)
        path = write_capture(result, a.output_dir, a.retention_days)
    except Exception as exc:
        print(f"capture failed: {_error(exc)}")
        return 1
    print(path)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
