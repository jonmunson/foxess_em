"""Offline unit tests for version selection, runner outcomes and safe reporting."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


w = load("watchdog", ROOT / "scripts/compatibility/watchdog.py")
r = load("report", ROOT / "scripts/compatibility/report.py")


def metadata(*versions):
    return {"releases": {version: [{"requires_python": spec, "yanked": yanked}] for version, spec, yanked in versions}}


def test_global_latest_and_python_patch_floor():
    lanes = w.resolve_lanes(metadata(("2026.1.0", ">=3.13.2", False), ("2026.2.0b1", ">=3.14.2", False)))
    assert lanes["stable"].version == "2026.1.0"
    assert lanes["stable"].python == "3.13"
    assert lanes["preview"].python == "3.14"


@pytest.mark.parametrize("old_preview", ["2025.12.0b1", "2026.1.0b7"])
def test_old_beta_does_not_masquerade_as_new_preview(old_preview):
    lanes = w.resolve_lanes(metadata(("2026.1.0", ">=3.13", False), (old_preview, ">=3.13", False)))
    assert lanes["preview"] is None


def test_empty_and_yanked_releases_ignored():
    data = metadata(("2026.1.0", ">=3.13", False), ("2026.3.0", ">=3.14", True))
    data["releases"]["2026.4.0"] = []
    data["releases"]["not-a-version"] = [{}]
    assert w.resolve_lanes(data)["stable"].version == "2026.1.0"


@pytest.mark.parametrize("data", [{"releases": {}}, metadata(("2026.1.0b1", ">=3.13", False))])
def test_missing_stable_is_not_success(data):
    with pytest.raises(ValueError):
        w.resolve_lanes(data)


def test_missing_python_metadata_is_not_silently_guessed():
    with pytest.raises(ValueError):
        w.python_for("")


@pytest.mark.parametrize("codes,status,stage", [([1], "infrastructure-failure", "venv"), ([0, 1], "infrastructure-failure", "install"), ([0, 0, 1], "infrastructure-failure", "freeze"), ([0, 0, 0, 0], "passed", "pytest"), ([0, 0, 0, 1], "test-failure", "pytest"), ([0, 0, 0, 2], "infrastructure-failure", "pytest"), ([0, 0, 0, 124], "infrastructure-failure", "pytest")])
def test_runner_writes_result_even_on_failure(tmp_path, monkeypatch, codes, status, stage):
    calls = []
    results = iter(codes)

    def command(cmd, cwd, log, timeout):
        calls.append(cmd)
        return next(results)

    monkeypatch.setattr(w, "run_command", command)
    out = tmp_path / "artifacts/stable"
    result = w.execute_lane(ROOT, "2026.1.0", "stable", out)
    assert result["status"] == status
    assert result["stage"] == stage
    assert json.loads((out / "result.json").read_text()) == result
    if len(calls) > 1:
        assert "homeassistant==2026.1.0" in calls[1]
    if len(calls) > 3:
        assert "pytest-compat.ini" in calls[3]


@pytest.mark.parametrize("exception,code", [(subprocess.TimeoutExpired(["python"], 1), 124), (OSError("synthetic missing executable"), 127)])
def test_subprocess_failures_are_logged(tmp_path, monkeypatch, exception, code):
    def fail(*args, **kwargs):
        raise exception
    monkeypatch.setattr(w.subprocess, "run", fail)
    assert w.run_command(["python"], ROOT, tmp_path / "log", 1) == code
    assert (tmp_path / "log").read_text()


def test_no_preview_does_not_fail_successful_stable():
    assert r.summarize({"stable": {"status": "passed"}, "preview": {"status": "no-preview"}})["green"]


@pytest.mark.parametrize("results", [{}, {"stable": {"status": "passed"}}, {"stable": {"status": "no-preview"}, "preview": {"status": "passed"}}, {"stable": {"status": "passed"}, "preview": {"status": "test-failure"}}])
def test_missing_or_failed_lanes_do_not_close_issue(results):
    assert not r.summarize(results)["green"]
    assert r.reconcile(results, [{"number": 12, "body": "spec"}, {"number": 42, "body": r.MARKER}])["action"] == "update"


def test_reporter_deduplicates_and_never_closes_unrelated_issues():
    existing = [{"number": 12, "body": "spec"}, {"number": 43, "body": r.MARKER}, {"number": 42, "body": r.MARKER}]
    failed = r.reconcile({}, existing)
    assert failed["number"] == 42 and failed["duplicates"] == [43]
    green = {lane: {"status": "passed"} for lane in ["stable", "preview"]}
    assert r.reconcile(green, existing) == {"action": "close", "numbers": [42, 43]}


def test_bad_artifact_is_failure_and_junit_trace_is_reported(tmp_path):
    directory = tmp_path / "compatibility-stable"
    directory.mkdir()
    (directory / "result.json").write_text('{"lane":"wrong"}')
    assert r.load_results(tmp_path)["stable"]["status"] == "invalid-artifact"
    (directory / "junit.xml").write_text('<testsuite><testcase classname="synthetic" name="regression"><failure>expected error</failure></testcase></testsuite>')
    body = r.issue_body({}, tmp_path, "https://example.invalid/run")
    assert "synthetic.regression" in body and "expected error" in body


def test_reporter_rejects_oversized_or_non_utf8_results(tmp_path):
    directory = tmp_path / "compatibility-stable"
    directory.mkdir()
    (directory / "result.json").write_bytes(b"{" + b"x" * r.MAX_RESULT_BYTES + b"}")
    assert r.load_results(tmp_path)["stable"] == {"lane": "stable", "status": "invalid-artifact"}
    (directory / "result.json").write_bytes(b"\xff\xfe")
    assert r.load_results(tmp_path)["stable"]["status"] == "invalid-artifact"


def test_reporter_rejects_oversized_junit_without_parsing_it(tmp_path):
    directory = tmp_path / "compatibility-stable"
    directory.mkdir()
    (directory / "junit.xml").write_bytes(b"<testsuite>" + b"x" * r.MAX_JUNIT_BYTES + b"</testsuite>")
    body = r.issue_body({}, tmp_path, "https://example.invalid/run")
    assert "JUnit unreadable; use the workflow logs." in body


def test_reconcile_ignores_malformed_issue_rows():
    existing = [{"number": "12", "body": r.MARKER}, {"number": 13, "body": None}, "bad-row"]
    assert r.reconcile({}, existing) == {"action": "create", "number": None, "duplicates": []}


def test_reporter_keeps_artifact_markdown_inside_fences(tmp_path):
    directory = tmp_path / "compatibility-stable"
    directory.mkdir()
    (directory / "junit.xml").write_text(
        '<testsuite><testcase name="synthetic"><failure>```\n# injected heading\n```</failure></testcase></testsuite>'
    )
    body = r.issue_body({"stable": {"status": "bad\n# injected status", "detail": "```"}}, tmp_path, "https://example.invalid/run")
    assert "### stable: invalid-artifact" in body
    assert "````json" in body
    assert "````text\n" in body
    assert "### stable: bad" not in body


def test_pypi_adapter_can_be_tested_without_network(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self):
            return json.dumps(metadata(("2026.1.0", ">=3.13", False))).encode()
    monkeypatch.setattr(w.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    assert w.resolve_lanes(w.published())["stable"].version == "2026.1.0"


def test_workflow_security_and_dynamic_lanes():
    import yaml
    active = ROOT / ".github/workflows/compatibility.yml"
    path = active if active.exists() else ROOT / "docs/workflows/ha-compatibility-watchdog.yml"
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch", "schedule"}
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert "fromJSON" in jobs["compatibility"]["strategy"]["matrix"]
    assert "preview" in jobs["compatibility"]["continue-on-error"]
    guard = jobs["report"]["if"]
    assert "schedule" in guard and "workflow_dispatch" in guard
    assert "default_branch" in guard
    assert jobs["report"]["permissions"]["issues"] == "write"
    for name, job in jobs.items():
        assert "timeout-minutes" in job
        if name != "report":
            assert "issues" not in job.get("permissions", {})
        for step in job["steps"]:
            if str(step.get("uses", "")).startswith("actions/checkout"):
                assert step["with"]["persist-credentials"] == "false"
            if str(step.get("uses", "")).startswith("actions/upload-artifact"):
                assert step["with"]["retention-days"] == "7"
                assert "venv" not in step["with"]["path"]


def test_reporter_create_reads_back_exact_target(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "synthetic/repo")
    monkeypatch.setenv("WATCHDOG_RUN_URL", "https://example.invalid/run")
    calls = []
    body = r.issue_body({}, "artifacts", "https://example.invalid/run")

    def fake_gh(*args):
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return "[]"
        if args[:2] == ("issue", "create"):
            return "https://example.invalid/issues/123\n"
        if args[:2] == ("issue", "view"):
            return json.dumps({"state": "OPEN", "body": body})
        raise AssertionError(args)

    monkeypatch.setattr(r, "gh", fake_gh)
    r.main()
    assert [c[1] for c in calls] == ["list", "create", "view"]


def test_reporter_recovery_only_closes_marked_issue(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "synthetic/repo")
    monkeypatch.setenv("WATCHDOG_RUN_URL", "https://example.invalid/run")
    monkeypatch.setattr(r, "load_results", lambda path: {"stable": {"status": "passed"}, "preview": {"status": "no-preview"}})
    calls = []

    def fake_gh(*args):
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([{"number": 12, "body": "spec"}, {"number": 123, "body": r.MARKER}])
        if args[:2] == ("issue", "view"):
            return '{"state":"CLOSED"}'
        return ""

    monkeypatch.setattr(r, "gh", fake_gh)
    r.main()
    assert calls[1][0:3] == ("issue", "close", "123")
    assert len(calls) == 3
