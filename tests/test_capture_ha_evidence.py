import datetime as dt, json, os, tempfile, unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import capture_ha_evidence as c


class T(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 10, 25, tzinfo=dt.timezone.utc)
        self.states = [
            {"entity_id": e, "state": "ok", "attributes": {"a": 1}} for e in c.ENTITIES
        ]

    def get(self, url, token):
        return self.states if url.endswith("/api/states") else []

    def test_actual_enhanced_ids_and_snapshot_default(self):
        r = c.capture("http://ha", "x", self.now, getter=self.get)
        self.assertEqual(tuple(c.ENTITIES[:5]), c.ENHANCED_ENTITIES)
        self.assertEqual(r["history"], {})
        self.assertEqual(r["errors"], [])

    def test_missing_required_is_error(self):
        r = c.capture("http://ha", "x", self.now, getter=lambda u, t: [])
        self.assertTrue(any(x.startswith("missing_required:") for x in r["errors"]))

    def test_bad_shape_and_offline(self):
        r = c.capture("http://ha", "x", self.now, getter=lambda u, t: {})
        self.assertIn("states", r["errors"])

    def test_private_and_retention(self):
        r = c.capture("http://ha", "x", self.now, getter=self.get)
        with tempfile.TemporaryDirectory() as d:
            p = c.write_capture(r, Path(d), 45, now=self.now)
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            old = Path(d) / "capture-20260801T000000Z.json"
            old.write_text("{}")
            new = Path(d) / "capture-20261024T000000Z.json"
            new.write_text("{}")
            c.write_capture(r, Path(d), 45, now=self.now)
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())

    def test_bounds(self):
        with self.assertRaises(ValueError):
            c.write_capture({}, Path(tempfile.mkdtemp()), 13)
        with self.assertRaises(ValueError):
            c.capture("http://ha", "x", history_days=-1, getter=self.get)

    def test_url_safety(self):
        for u in ("http://u:p@ha", "http://ha/?x=1", "ftp://ha"):
            with self.assertRaises(ValueError):
                c.capture(u, "x", getter=self.get)


def test_capture_roundtrip_and_same_timestamp_no_loss(tmp_path):
    result = {"captured_at": "2026-10-25T20:00:00+00:00", "errors": []}
    now = dt.datetime.fromisoformat(result["captured_at"])
    first = c.write_capture(result, tmp_path, now=now)
    second = c.write_capture(result, tmp_path, now=now)
    assert first != second
    assert json.loads(first.read_text()) == result
    assert json.loads(second.read_text()) == result
    assert tmp_path.stat().st_mode & 0o777 == 0o700


def test_evaluation_timestamp_is_not_confused_with_acquisition():
    now = dt.datetime(2026, 10, 25, 20, tzinfo=dt.timezone.utc)
    states = [{"entity_id": e, "state": "ok", "attributes": {}} for e in c.ENTITIES]
    status = next(
        s for s in states if s["entity_id"] == "sensor.foxess_enhanced_status"
    )
    status["attributes"]["evaluation_timestamp"] = "2026-10-25T18:00:00+00:00"
    result = c.capture("http://ha", "x", now, getter=lambda u, t: states)
    assert result["freshness"]["controller_evaluation"]["status"] == "stale"
    assert result["freshness"]["controller_evaluation"]["age_seconds"] == 7200
    assert (
        result["freshness"]["controller_evaluation_timestamp"] != result["captured_at"]
    )
    for stamp, expected in [
        (None, "unknown"),
        ("bad", "invalid_timestamp"),
        ("2026-10-25T20:00:00", "invalid_timestamp"),
        ("2026-10-25T20:10:00Z", "future_timestamp"),
        ("2026-10-25T19:59:00Z", "recent"),
    ]:
        assert c.timestamp_freshness(stamp, now)["status"] == expected


def test_history_structure_errors_recorded():
    states = [{"entity_id": e, "state": "ok"} for e in c.ENTITIES]
    result = c.capture(
        "http://ha",
        "x",
        history_days=10,
        getter=lambda u, t: states if u.endswith("/api/states") else {},
    )
    assert "history" in result["errors"]


def test_offline_error_does_not_leak_token():
    def failing(url, token):
        raise OSError("sensitive-token")

    result = c.capture("http://ha", "sensitive-token", getter=failing)
    assert "states" in result["errors"]
    assert "sensitive-token" not in json.dumps(result)


def test_only_get_requests_and_redirect_guard():
    from unittest.mock import patch
    from io import StringIO

    class Opener:
        def open(self, request, timeout):
            assert request.get_method() == "GET"
            assert request.full_url == "http://ha/api/states"
            assert request.get_header("Authorization") == "Bearer private"
            return StringIO("[]")

    with patch.object(c.urllib.request, "build_opener", return_value=Opener()):
        assert c.get_json("http://ha/api/states", "private") == []
    import pytest

    guard = c.SameOriginRedirect("http://ha")
    request = c.urllib.request.Request("http://ha/api/states")
    with pytest.raises(ValueError):
        guard.redirect_request(
            request, None, 302, "redirect", {}, "http://other/api/states"
        )


def test_main_offline_returns_failure_and_preserves_record(tmp_path):
    from unittest.mock import patch

    with patch.object(
        sys, "argv", ["capture", "--output-dir", str(tmp_path)]
    ), patch.object(c, "config", return_value=("http://ha", "x")), patch.object(
        c,
        "capture",
        return_value={"captured_at": "2026-10-25T20:00:00+00:00", "errors": ["states"]},
    ):
        assert c.main() == 1
    assert len(list(tmp_path.glob("capture-*.json"))) == 1


if __name__ == "__main__":
    unittest.main()
