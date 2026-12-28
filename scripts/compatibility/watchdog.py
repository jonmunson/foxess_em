#!/usr/bin/env python3
"""Resolve published HA lanes; run a real, isolated functional test suite."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

PYPI = "https://pypi.org/pypi/homeassistant/json"


@dataclass(frozen=True)
class Release:
    version: str
    requires_python: str
    python: str


def published():
    with urllib.request.urlopen(PYPI, timeout=30) as response:
        return json.load(response)


def python_for(spec):
    """Select a minor series whose latest patch meets Requires-Python.

    setup-python supplies the latest patch of that series; pip still enforces
    the exact published constraint. Do not silently fall back to an old Python.
    """
    if not spec:
        raise ValueError("Release has no Requires-Python metadata")
    allowed = SpecifierSet(spec)
    for minor in range(9, 30):
        if Version(f"3.{minor}.999") in allowed:
            return f"3.{minor}"
    raise ValueError(f"No supported Python minor series for {spec}")


def resolve_lanes(data):
    candidates = []
    for raw, files in data.get("releases", {}).items():
        try:
            version = Version(raw)
        except InvalidVersion:
            continue
        usable = [f for f in files if not f.get("yanked", False)]
        if not usable or version.is_devrelease:
            continue
        spec = next((f.get("requires_python") for f in usable if f.get("requires_python")), None)
        candidates.append((version, raw, spec))
    stable = max((v for v in candidates if not v[0].is_prerelease), default=None)
    if stable is None:
        raise ValueError("No non-yanked stable Home Assistant release published")
    preview = max((v for v in candidates if v[0].is_prerelease and v[0] > stable[0]), default=None)

    def release(item):
        return Release(item[1], item[2], python_for(item[2])) if item else None

    return {"stable": release(stable), "preview": release(preview)}


def run_command(command, cwd, path, timeout):
    with path.open("w") as log:
        try:
            return subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False).returncode
        except subprocess.TimeoutExpired:
            log.write("\nWatchdog command timeout\n")
            return 124
        except OSError as error:
            log.write(f"\n{type(error).__name__}: {error}\n")
            return 127


def execute_lane(repo, release, lane, output, python=sys.executable):
    repo, output = Path(repo).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    venv = output.parent / f".venv-{lane}"
    command = [str(venv / "bin/python"), "-m", "pytest", "-c", "pytest-compat.ini", "--junitxml", str(output / "junit.xml")]
    result = {
        "lane": lane, "ha": release, "python": sys.version.split()[0],
        "status": "infrastructure-failure", "command": command,
        "commit": os.environ.get("GITHUB_SHA", "local"),
        "run_url": os.environ.get("WATCHDOG_RUN_URL", "local"),
    }
    try:
        rc = run_command([python, "-m", "venv", str(venv)], repo, output / "venv.log", 120)
        if rc:
            result.update(returncode=rc, stage="venv")
            return result
        exe = str(venv / "bin/python")
        rc = run_command([exe, "-m", "pip", "install", "--disable-pip-version-check", f"homeassistant=={release}", "-r", "requirements-compat.txt"], repo, output / "install.log", 1200)
        if rc:
            result.update(returncode=rc, stage="install")
            return result
        rc = run_command([exe, "-m", "pip", "freeze"], repo, output / "freeze.txt", 60)
        if rc:
            result.update(returncode=rc, stage="freeze")
            return result
        rc = run_command(command, repo, output / "pytest.log", 900)
        result.update(returncode=rc, stage="pytest", status="passed" if rc == 0 else "test-failure" if rc == 1 else "infrastructure-failure")
        return result
    finally:
        (output / "result.json").write_text(json.dumps(result, indent=2) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    resolver = sub.add_parser("resolve")
    resolver.add_argument("--output", required=True)
    resolver.add_argument("--github-output")
    runner = sub.add_parser("run")
    runner.add_argument("--release", required=True)
    runner.add_argument("--lane", choices=["stable", "preview"], required=True)
    runner.add_argument("--output-dir", required=True)
    runner.add_argument("--repo", default=".")
    args = parser.parse_args(argv)
    if args.command == "resolve":
        lanes = resolve_lanes(published())
        # An absent preview remains a lane with an explicit no-preview result.
        matrix = {"include": [{"lane": lane, **asdict(release), "available": True} if release else {"lane": lane, "available": False, "python": lanes["stable"].python, "version": ""} for lane, release in lanes.items()]}
        Path(args.output).write_text(json.dumps(matrix, indent=2) + "\n")
        if args.github_output:
            with open(args.github_output, "a") as handle:
                handle.write("matrix=" + json.dumps(matrix, separators=(",", ":")) + "\n")
        print(json.dumps(matrix, indent=2))
        return 0
    # Reject bad/unexpected inputs before interpolating a pip requirement.
    if str(Version(args.release)) != args.release:
        parser.error("release must be a canonical published version")
    result = execute_lane(args.repo, args.release, args.lane, args.output_dir)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
