#!/usr/bin/env python3
"""Report setup requirements from a small set of common project files."""

import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def installed_python_packages():
    return {re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower() for dist in importlib.metadata.distributions() if dist.metadata.get("Name")}


def env_names(path):
    names = set()
    if not path.exists():
        return names
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, _value = line.partition("=")
        name = name.strip()
        if separator and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            names.add(name)
    return names


def parse_node_version(value):
    match = re.fullmatch(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", value)
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def version_satisfies(actual, wanted):
    """Check a deliberately small, standard-library-only Node range subset."""
    actual_version = parse_node_version(actual)
    if actual_version is None:
        return None
    wanted = wanted.strip()
    if wanted.startswith("^"):
        lower = parse_node_version(wanted[1:])
        if lower is None:
            return None
        if lower[0] > 0:
            upper = (lower[0] + 1, 0, 0)
        elif lower[1] > 0:
            upper = (0, lower[1] + 1, 0)
        else:
            upper = (0, 0, lower[2] + 1)
        return actual_version >= lower and actual_version < upper

    wildcard = re.fullmatch(r"(\d+)\.(?:x|\*)", wanted, re.IGNORECASE)
    if wildcard:
        return actual_version[0] == int(wildcard.group(1))

    partial = re.fullmatch(r"v?(\d+)(?:\.(\d+))?", wanted)
    if partial:
        components = tuple(int(part) for part in partial.groups() if part is not None)
        return actual_version[:len(components)] == components

    wanted = re.sub(r"(>=|<=|>|<|=)\s+(?=v?\d)", r"\1", wanted)
    pieces = wanted.split()
    if not pieces:
        return None
    for piece in pieces:
        match = re.fullmatch(r"(>=|<=|>|<|=)?v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", piece)
        if not match:
            return None
        operator, major, minor, patch = match.groups()
        target = (int(major), int(minor or 0), int(patch or 0))
        operator = operator or "="
        valid = {
            ">=": actual_version >= target,
            "<=": actual_version <= target,
            ">": actual_version > target,
            "<": actual_version < target,
            "=": actual_version == target,
        }[operator]
        if not valid:
            return False
    return True


def nvmrc_satisfied(actual, wanted):
    if wanted.startswith("lts/"):
        return True
    wanted_version = parse_node_version(wanted)
    actual_version = parse_node_version(actual)
    if wanted_version is None or actual_version is None:
        return actual == (wanted if wanted.startswith("v") else f"v{wanted}")
    components = len(wanted.removeprefix("v").split("."))
    return actual_version[:components] == wanted_version[:components]


def check_repo(repo):
    missing = []
    notes = []
    ok = []
    supported_files = ("package.json", "requirements.txt", ".nvmrc", ".env.example")
    if not any((repo / name).is_file() for name in supported_files):
        notes.append("No supported config files found")

    package_json = repo / "package.json"
    if package_json.exists():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8"))
            packages = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            node_modules = repo / "node_modules"
            if packages and not node_modules.is_dir():
                missing.append("npm packages (run npm install)")
            elif node_modules.is_dir():
                for name in packages:
                    if (node_modules / name).exists():
                        ok.append(f"npm package {name} is installed")
                    else:
                        missing.append(f"npm package: {name}")

            engine_range = data.get("engines", {}).get("node") if isinstance(data.get("engines", {}), dict) else None
            if engine_range:
                if not shutil.which("node"):
                    missing.append(f"Node.js {engine_range} (node not found)")
                else:
                    try:
                        actual = subprocess.check_output(["node", "--version"], text=True, stderr=subprocess.DEVNULL).strip()
                        satisfies = version_satisfies(actual, str(engine_range))
                        if satisfies is None:
                            notes.append("Could not check package.json engines.node range")
                        elif not satisfies:
                            missing.append(f"Node.js {engine_range} (found {actual})")
                        else:
                            ok.append(f"Node.js {actual} meets {engine_range}")
                    except (OSError, subprocess.CalledProcessError):
                        notes.append("Could not check package.json engines.node range")
        except (json.JSONDecodeError, OSError) as exc:
            notes.append(f"Could not read package.json: {exc}")

    requirements = repo / "requirements.txt"
    if requirements.exists():
        notes.append("Python packages checked against the current Python environment, not the repo's virtual environment")
        installed = installed_python_packages()
        for line in requirements.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            if line.startswith("-"):
                notes.append("Skipped a requirements.txt option line")
                continue
            if re.match(r"(?:git\+)?[A-Za-z][A-Za-z0-9+.-]*://", line):
                notes.append("Skipped a URL requirement in requirements.txt")
                continue
            match = re.match(r"([A-Za-z0-9_.-]+)", line)
            if match:
                name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
                if name not in installed:
                    missing.append(f"Python package: {match.group(1)}")
                else:
                    ok.append(f"Python package {match.group(1)} is installed")

    nvmrc = repo / ".nvmrc"
    if nvmrc.exists():
        wanted = nvmrc.read_text(encoding="utf-8").strip()
        if wanted:
            if not shutil.which("node"):
                missing.append(f"Node.js {wanted} (node not found)")
            else:
                try:
                    actual = subprocess.check_output(["node", "--version"], text=True, stderr=subprocess.DEVNULL).strip()
                    if not nvmrc_satisfied(actual, wanted):
                        missing.append(f"Node.js {wanted} (found {actual})")
                    else:
                        ok.append(f"Node.js {actual} matches .nvmrc ({wanted})")
                except (OSError, subprocess.CalledProcessError):
                    missing.append(f"Node.js {wanted} (could not check version)")

    env_example = repo / ".env.example"
    if env_example.exists():
        defined_in_repo = env_names(repo / ".env")
        for line in env_example.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            name = line.split("=", 1)[0].strip()
            if name:
                if name in os.environ or name in defined_in_repo:
                    ok.append(f"Environment variable {name} is defined")
                else:
                    missing.append(f"Environment variable: {name}")

    return missing, notes, ok


def main():
    if len(sys.argv) != 2:
        print(f"Usage: {Path(sys.argv[0]).name} REPO_PATH", file=sys.stderr)
        return 2
    repo = Path(sys.argv[1]).expanduser().resolve()
    if not repo.is_dir():
        print(f"Not a directory: {repo}", file=sys.stderr)
        return 2
    missing, notes, ok = check_repo(repo)
    print(f"Repo: {repo}")
    print("\nMissing:")
    if missing:
        for item in missing:
            print(f"  {item}")
    else:
        print("  Nothing detected")
    print("\nOK:")
    if ok:
        for item in ok:
            print(f"  {item}")
    else:
        print("  No checks passed")
    for note in notes:
        print(f"Note: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
