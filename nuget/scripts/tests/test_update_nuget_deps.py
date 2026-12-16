import json
import os
import sys
import unittest
from unittest import mock

import scripts.update_nuget_deps as module


def _report(*packages):
    return json.dumps(
        {
            "version": 1,
            "projects": [
                {
                    "path": "/workspace/App.csproj",
                    "frameworks": [
                        {"framework": "net10.0", "topLevelPackages": list(packages)}
                    ],
                }
            ],
        }
    )


def _package(package_id, requested, latest):
    return {
        "id": package_id,
        "requestedVersion": requested,
        "resolvedVersion": requested,
        "latestVersion": latest,
    }


class TestGetOutdatedPackages(unittest.TestCase):
    def _run(self, report, include_prerelease=False):
        with mock.patch.object(
            module.subprocess, "run", return_value=mock.Mock(stdout=report)
        ) as run:
            outdated = module.get_outdated_packages("App.csproj", include_prerelease)
        return outdated, run.call_args.args[0]

    def test_returns_packages_with_newer_plain_versions(self):
        cases = [
            (
                "patch",
                _package("Serilog", "4.0.0", "4.0.1"),
                {"Serilog": ("4.0.0", "4.0.1")},
            ),
            (
                "major",
                _package("xunit", "2.9.3", "3.0.0"),
                {"xunit": ("2.9.3", "3.0.0")},
            ),
            (
                "prerelease target",
                _package("Foo", "1.0.0", "2.0.0-beta.1"),
                {"Foo": ("1.0.0", "2.0.0-beta.1")},
            ),
            ("version range", _package("Bar", "[1.0.0, 2.0.0)", "2.1.0"), {}),
            ("floating version", _package("Baz", "1.*", "1.5.0"), {}),
            ("no newer version", _package("Qux", "1.0.0", "1.0.0"), {}),
            (
                "missing latest",
                _package("Quux", "1.0.0", "Not found at the sources"),
                {},
            ),
        ]
        for name, package, expected in cases:
            with self.subTest(name):
                outdated, _ = self._run(_report(package))
                self.assertEqual(outdated, expected)

    def test_lists_outdated_packages_as_json(self):
        _, command = self._run(_report())
        self.assertEqual(
            command,
            [
                "dotnet",
                "package",
                "list",
                "--project",
                "App.csproj",
                "--outdated",
                "--format",
                "json",
            ],
        )

    def test_includes_prerelease_when_requested(self):
        _, command = self._run(_report(), include_prerelease=True)
        self.assertEqual(command[-1], "--include-prerelease")


class TestProcessProject(unittest.TestCase):
    def test_updates_each_outdated_package_to_its_latest_version(self):
        outdated = {"Zeta": ("1.0.0", "1.1.0"), "Alpha": ("2.0.0", "3.0.0")}
        with mock.patch.object(module, "get_outdated_packages", return_value=outdated):
            with mock.patch.object(module.subprocess, "run") as run:
                updates = module.process_project("App.csproj")

        self.assertEqual(
            updates, [("Alpha", "2.0.0", "3.0.0"), ("Zeta", "1.0.0", "1.1.0")]
        )
        self.assertEqual(
            [call.args[0][-1] for call in run.call_args_list],
            ["Alpha@3.0.0", "Zeta@1.1.0"],
        )

    def test_skips_project_when_listing_fails(self):
        error = module.subprocess.CalledProcessError(1, ["dotnet", "package", "list"])
        with mock.patch.object(module, "get_outdated_packages", side_effect=error):
            self.assertEqual(module.process_project("App.csproj"), [])

    def test_skips_package_when_update_fails(self):
        outdated = {"Alpha": ("1.0.0", "2.0.0"), "Beta": ("1.0.0", "1.1.0")}
        error = module.subprocess.CalledProcessError(1, ["dotnet", "package", "update"])
        with mock.patch.object(module, "get_outdated_packages", return_value=outdated):
            with mock.patch.object(module.subprocess, "run", side_effect=[error, None]):
                updates = module.process_project("App.csproj")

        self.assertEqual(updates, [("Beta", "1.0.0", "1.1.0")])


class TestMain(unittest.TestCase):
    def _main(self, updates):
        with mock.patch.object(module, "process_project", return_value=updates):
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": "github_output"}):
                with mock.patch("builtins.open", mock.mock_open()) as open_file:
                    with mock.patch.object(sys, "argv", ["script", "App.csproj"]):
                        module.main()
        return open_file

    def test_writes_dep_updates_to_github_output(self):
        open_file = self._main([("Serilog", "4.0.0", "4.0.1")])

        open_file.assert_called_once_with("github_output", "a")
        written = open_file().write.call_args.args[0]
        self.assertIn("dep_updates", written)
        self.assertIn("Serilog\t4.0.0\t4.0.1\tApp.csproj", written)

    def test_no_output_when_no_updates(self):
        self._main([]).assert_not_called()


if __name__ == "__main__":
    unittest.main()
