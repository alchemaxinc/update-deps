#!/usr/bin/env python3
"""Update NuGet package references with the .NET SDK package commands."""

import argparse
import json
import os
import re
import subprocess

PLAIN_VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+){1,3}(?:-[0-9A-Za-z.-]+)?$")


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

    result = subprocess.run(command, capture_output=True, text=True, check=True)
    report = json.loads(result.stdout)

    outdated = {}
    for project in report.get("projects", []):
        for framework in project.get("frameworks", []):
            for package in framework.get("topLevelPackages", []):
                requested = package.get("requestedVersion", "")
                latest = package.get("latestVersion", "")
                if not PLAIN_VERSION_PATTERN.match(requested):
                    print(
                        f"::warning::Skipping {package['id']} in {project_path}: "
                        f"version range '{requested}' is not a plain version."
                    )
                    continue
                if not PLAIN_VERSION_PATTERN.match(latest) or latest == requested:
                    continue
                outdated[package["id"]] = (requested, latest)
    return outdated


def process_project(project_path, include_prerelease=False):
    """Update outdated packages in a project and return the changes."""
    try:
        outdated = get_outdated_packages(project_path, include_prerelease)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"::warning::Failed to list packages in {project_path}: {error}")
        return []

    updates = []
    for package_id, (old, new) in sorted(outdated.items()):
        try:
            subprocess.run(
                [
                    "dotnet",
                    "package",
                    "update",
                    "--project",
                    project_path,
                    f"{package_id}@{new}",
                ],
                check=True,
            )
        except subprocess.CalledProcessError as error:
            print(
                f"::warning::Failed to update {package_id} in {project_path}: {error}"
            )
            continue

        updates.append((package_id, old, new))
        print(f"::notice::Updated {package_id} from {old} to {new} in {project_path}")
    return updates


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
    for project_path in projects:
        for name, old, new in process_project(project_path, args.include_prerelease):
            records += f"{name}\t{old}\t{new}\t{project_path}\n"

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output and records:
        with open(github_output, "a") as f:
            f.write(f"dep_updates<<ENDOFUPDATES\n{records}ENDOFUPDATES\n")

    if not records:
        print("::notice::All NuGet packages are up to date")


if __name__ == "__main__":
    main()
