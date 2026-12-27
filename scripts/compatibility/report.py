#!/usr/bin/env python3
"""Reconcile one watchdog issue; run only in the guarded default-branch job."""
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

MARKER = "<!-- foxess-em-ha-watchdog-v1 -->"


def summarize(results):
    failures = []
    for lane in ("stable", "preview"):
        status = results.get(lane, {}).get("status", "missing-artifact")
        if status != "passed" and not (lane == "preview" and status == "no-preview"):
            failures.append(lane)
    return {"green": not failures, "failures": failures}


def reconcile(results, existing):
    # Never close arbitrary labelled issues or the specification issue.
    matching = sorted((i for i in existing if MARKER in (i.get("body") or "")), key=lambda i: i["number"])
    if summarize(results)["green"]:
        return {"action": "close", "numbers": [i["number"] for i in matching]}
    return {"action": "update" if matching else "create", "number": matching[0]["number"] if matching else None,
            "duplicates": [i["number"] for i in matching[1:]]}


def load_results(directory):
    results = {}
    for path in Path(directory).glob("compatibility-*/result.json"):
        lane = path.parent.name.removeprefix("compatibility-")
        if lane not in ("stable", "preview"):
            continue
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or data.get("lane") != lane:
                raise ValueError("wrong artifact lane")
        except (ValueError, OSError):
            data = {"lane": lane, "status": "invalid-artifact"}
        results[lane] = data
    return results


def issue_body(results, directory, run_url):
    lines = [MARKER, "## Home Assistant compatibility watchdog", "", f"Run and downloadable logs: {run_url}", "Specification: #12. No automatic production changes.", ""]
    for lane in ("stable", "preview"):
        result = results.get(lane, {})
        lines += [f"### {lane}: {result.get('status', 'missing-artifact')}",
                  "```json", json.dumps(result, indent=2), "```"]
        junit = Path(directory) / f"compatibility-{lane}" / "junit.xml"
        if junit.exists():
            try:
                failures = ET.parse(junit).getroot().findall(".//testcase")
                snippets = []
                for case in failures:
                    node = case.find("failure")
                    if node is None:
                        node = case.find("error")
                    if node is not None:
                        snippets.append(f"{case.get('classname')}.{case.get('name')}: {(node.text or '')[:1800]}")
                if snippets:
                    lines += ["Failing tests (first five):", "```text", "\n".join(snippets[:5]), "```"]
            except (ET.ParseError, OSError):
                lines.append("JUnit unreadable; use the workflow logs.")
    lines += ["", "## Resume", "1. Inspect this run's exact tested commit and install/freeze/pytest artifacts.",
              "2. Follow docs/ha-compatibility-watchdog.md; reproduce with the recorded Python and HA versions.",
              "3. Distinguish runtime regressions from test-harness or dependency-install failures.",
              "4. Propose a separate reviewed fix. Do not weaken/skip a failing regression, merge, release or change live HA automatically."]
    return "\n".join(lines)


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    run_url = os.environ["WATCHDOG_RUN_URL"]
    results = load_results("artifacts")
    existing = json.loads(gh("issue", "list", "--repo", repo, "--state", "open", "--limit", "1000", "--json", "number,body"))
    action = reconcile(results, existing)
    body = issue_body(results, "artifacts", run_url)
    if action["action"] == "close":
        for number in action["numbers"]:
            gh("issue", "close", str(number), "--repo", repo, "--comment", "All current compatibility lanes recovered. " + run_url)
            assert json.loads(gh("issue", "view", str(number), "--repo", repo, "--json", "state"))["state"] == "CLOSED"
        return
    if action["action"] == "create":
        url = gh("issue", "create", "--repo", repo, "--title", "HA compatibility watchdog: failure detected", "--body", body).strip()
        number = url.rsplit("/", 1)[-1]
    else:
        number = str(action["number"])
        gh("issue", "edit", number, "--repo", repo, "--body", body)
    target = json.loads(gh("issue", "view", number, "--repo", repo, "--json", "body,state"))
    assert target["state"] == "OPEN" and target["body"] == body
    for duplicate in action.get("duplicates", []):
        gh("issue", "close", str(duplicate), "--repo", repo, "--comment", f"Duplicate watchdog report; consolidated in #{number}.")
        assert json.loads(gh("issue", "view", str(duplicate), "--repo", repo, "--json", "state"))["state"] == "CLOSED"


if __name__ == "__main__":
    main()
