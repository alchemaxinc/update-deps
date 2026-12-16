#!/usr/bin/env python3
"""Update NuGet package references with the .NET SDK package commands."""

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

PLAIN_VERSION_PATTERN = re.compile(
    r"^\d+(?:\.\d+){0,3}(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
PACKAGE_ITEMS = ("PackageReference", "PackageVersion")


class ListError(Exception):
    """Raised when the SDK cannot list the packages of a project."""


def describe_failure(result):
    """Collect the reasons that dotnet reports for a failed command."""
    reasons = []
    try:
        report = json.loads(result.stdout or "{}")
        reasons += [problem.get("text", "") for problem in report.get("problems", [])]
    except json.JSONDecodeError:
        reasons.append((result.stdout or "").strip())
    reasons.append((result.stderr or "").strip())
    return "; ".join(reason for reason in reasons if reason) or "no details"


def get_outdated_packages(project_path, include_prerelease=False):
    """Return top-level packages with a newer version, keyed by package ID."""
    command = [
        "dotnet",
        "package",
        "list",
        "--project",
        project_path,
        "--outdated",
        "--format",
        "json",
    ]
    if include_prerelease:
        command.append("--include-prerelease")

    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ListError(describe_failure(result))
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ListError(f"unreadable output: {error}") from error

    found = {}
    for project in report.get("projects", []):
        for framework in project.get("frameworks", []):
            for package in framework.get("topLevelPackages", []):
                found.setdefault(package["id"], set()).add(
                    (
                        package.get("requestedVersion", ""),
                        package.get("latestVersion", ""),
                    )
                )

    outdated = {}
    for package_id, versions in found.items():
        if len(versions) > 1:
            print(
                f"::warning::Skipping {package_id} in {project_path}: "
                "the frameworks reference different versions."
            )
            continue
        requested, latest = next(iter(versions))
        if not PLAIN_VERSION_PATTERN.match(requested):
            print(
                f"::warning::Skipping {package_id} in {project_path}: "
                f"version '{requested}' is a range or a floating version."
            )
            continue
        if PLAIN_VERSION_PATTERN.match(latest) and latest != requested:
            outdated[package_id] = (requested, latest)
    return outdated


def package_version_files(project_path):
    """The project file and every Directory.Packages.props above it."""
    project = Path(project_path).resolve()
    files = [project]
    for directory in project.parents:
        props = directory / "Directory.Packages.props"
        if props.is_file():
            files.append(props)
    return files


def uses_property_version(project_path, package_id):
    """Whether the package version comes from an MSBuild property such as $(Ver)."""
    for path in package_version_files(project_path):
        try:
            root = ElementTree.parse(path).getroot()
        except (ElementTree.ParseError, OSError):
            continue
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] not in PACKAGE_ITEMS:
                continue
            if (
                element.get("Include") or element.get("Update", "")
            ).lower() != package_id.lower():
                continue
            version = element.get("Version") or "".join(
                child.text or ""
                for child in element
                if child.tag.rsplit("}", 1)[-1] == "Version"
            )
            if "$(" in version:
                return True
    return False


def process_project(project_path, include_prerelease=False):
    """Update outdated packages in a project.

    Returns the changes, or None when the project's packages cannot be listed.
    """
    try:
        outdated = get_outdated_packages(project_path, include_prerelease)
    except ListError as error:
        print(f"::warning::Failed to list packages in {project_path}: {error}")
        return None

    candidates = {}
    for package_id, (old, new) in sorted(outdated.items()):
        if uses_property_version(project_path, package_id):
            print(
                f"::warning::Skipping {package_id} in {project_path}: "
                "its version comes from an MSBuild property."
            )
            continue
        candidates[package_id] = (old, new)

    if not candidates:
        return []

    # Together first: packages that depend on each other, such as xunit and
    # xunit.core, can only move as a group.
    if run_update(project_path, candidates) is None:
        updated = candidates
    else:
        updated = {}
        for package_id, versions in candidates.items():
            failure = run_update(project_path, {package_id: versions})
            if failure is not None:
                print(
                    f"::warning::Failed to update {package_id} in {project_path}: "
                    f"{failure}"
                )
                continue
            updated[package_id] = versions

    updates = []
    for package_id, (old, new) in updated.items():
        updates.append((package_id, old, new))
        print(f"::notice::Updated {package_id} from {old} to {new} in {project_path}")
    return updates


def run_update(project_path, packages):
    """Update packages in one SDK call. Returns the failure reason, or None."""
    result = subprocess.run(
        ["dotnet", "package", "update", "--project", project_path]
        + [f"{package_id}@{new}" for package_id, (_, new) in packages.items()],
        capture_output=True,
        text=True,
        check=False,
    )
    return None if result.returncode == 0 else describe_failure(result)


def main():
    parser = argparse.ArgumentParser(
        description="Update NuGet package references to the latest versions."
    )
    parser.add_argument(
        "projects",
        nargs="*",
        help="Paths to project files to update",
    )
    parser.add_argument(
        "--projects-file",
        type=argparse.FileType("rb"),
        help="NUL-delimited file containing paths to project files to update",
    )
    parser.add_argument(
        "--include-prerelease",
        action="store_true",
        help="Consider prerelease versions when looking for updates",
    )
    args = parser.parse_args()

    projects = args.projects
    if args.projects_file:
        projects.extend(
            path.decode() for path in args.projects_file.read().split(b"\0") if path
        )
    if not projects:
        print("::warning::No project files provided")
        return

    records = ""
    failed = 0
    for project_path in projects:
        updates = process_project(project_path, args.include_prerelease)
        if updates is None:
            failed += 1
            continue
        for name, old, new in updates:
            records += f"{name}\t{old}\t{new}\t{project_path}\n"

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output and records:
        with open(github_output, "a") as f:
            f.write(f"dep_updates<<ENDOFUPDATES\n{records}ENDOFUPDATES\n")

    if failed == len(projects):
        print("::error::The action could not list the packages of any project")
        sys.exit(1)

    if not records and not failed:
        print("::notice::All NuGet packages are up to date")


if __name__ == "__main__":
    main()
