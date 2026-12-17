import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scripts.update_nuget_deps as module


def _report(*frameworks):
    return json.dumps(
        {
            "version": 1,
            "projects": [
                {
                    "path": "/workspace/App.csproj",
                    "frameworks": [
                        {
                            "framework": f"net{index}.0",
                            "topLevelPackages": list(packages),
                        }
                        for index, packages in enumerate(frameworks)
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


def _completed(returncode=0, stdout="", stderr=""):
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


class TestGetOutdatedPackages(unittest.TestCase):
    def _run(self, report, include_prerelease=False):
        with mock.patch.object(
            module.subprocess, "run", return_value=_completed(stdout=report)
        ) as run:
            outdated = module.get_outdated_packages("App.csproj", include_prerelease)
        return outdated, run.call_args.args[0]

    def test_returns_packages_with_newer_plain_versions(self):
        cases = [
            ("patch", [_package("A", "4.0.0", "4.0.1")], {"A": ("4.0.0", "4.0.1")}),
            ("major", [_package("A", "2.9.3", "3.0.0")], {"A": ("2.9.3", "3.0.0")}),
            ("single part", [_package("A", "3", "4.0.0")], {"A": ("3", "4.0.0")}),
            (
                "build metadata",
                [_package("A", "1.0.0+abc", "1.1.0")],
                {"A": ("1.0.0+abc", "1.1.0")},
            ),
            (
                "prerelease",
                [_package("A", "1.0.0", "2.0.0-beta.1")],
                {"A": ("1.0.0", "2.0.0-beta.1")},
            ),
            ("version range", [_package("A", "[1.0.0, 2.0.0)", "2.1.0")], {}),
            ("floating version", [_package("A", "1.*", "1.5.0")], {}),
            ("no newer version", [_package("A", "1.0.0", "1.0.0")], {}),
            (
                "missing latest",
                [_package("A", "1.0.0", "Not found at the sources")],
                {},
            ),
        ]
        for name, packages, expected in cases:
            with self.subTest(name):
                outdated, _ = self._run(_report(packages))
                self.assertEqual(outdated, expected)

    def test_frameworks_with_the_same_version_count_once(self):
        package = _package("A", "1.0.0", "2.0.0")
        outdated, _ = self._run(_report([package], [package]))
        self.assertEqual(outdated, {"A": ("1.0.0", "2.0.0")})

    def test_skips_packages_with_different_versions_per_framework(self):
        outdated, _ = self._run(
            _report(
                [_package("A", "1.0.0", "3.0.0")], [_package("A", "2.0.0", "3.0.0")]
            )
        )
        self.assertEqual(outdated, {})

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

    def test_reports_why_listing_failed(self):
        failure = _completed(
            returncode=1,
            stdout=json.dumps({"problems": [{"text": "Restore failed"}]}),
            stderr="feed unreachable",
        )
        with mock.patch.object(module.subprocess, "run", return_value=failure):
            with self.assertRaisesRegex(
                module.ListError, "Restore failed; feed unreachable"
            ):
                module.get_outdated_packages("App.csproj")


class TestUsesPropertyVersion(unittest.TestCase):
    def test_detects_versions_from_msbuild_properties(self):
        cases = [
            (
                "literal attribute",
                '<PackageReference Include="A" Version="1.0.0" />',
                None,
                False,
            ),
            (
                "property attribute",
                '<PackageReference Include="A" Version="$(AVersion)" />',
                None,
                True,
            ),
            (
                "property element",
                '<PackageReference Include="A"><Version>$(AVersion)</Version></PackageReference>',
                None,
                True,
            ),
            (
                "other package",
                '<PackageReference Include="B" Version="$(BVersion)" />',
                None,
                False,
            ),
            (
                "central literal",
                '<PackageReference Include="A" />',
                '<PackageVersion Include="A" Version="1.0.0" />',
                False,
            ),
            (
                "central property",
                '<PackageReference Include="A" />',
                '<PackageVersion Include="A" Version="$(AVersion)" />',
                True,
            ),
        ]
        for name, reference, central, expected in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                project = Path(root, "src", "App.csproj")
                project.parent.mkdir()
                project.write_text(
                    f"<Project><ItemGroup>{reference}</ItemGroup></Project>"
                )
                if central:
                    Path(root, "Directory.Packages.props").write_text(
                        f"<Project><ItemGroup>{central}</ItemGroup></Project>"
                    )
                self.assertEqual(
                    module.uses_property_version(str(project), "A"), expected
                )


class TestProcessProject(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(module, "uses_property_version", return_value=False)
        self.uses_property_version = patcher.start()
        self.addCleanup(patcher.stop)

    def test_updates_all_outdated_packages_together(self):
        outdated = {"Zeta": ("1.0.0", "1.1.0"), "Alpha": ("2.0.0", "3.0.0")}
        with mock.patch.object(module, "get_outdated_packages", return_value=outdated):
            with mock.patch.object(
                module.subprocess, "run", return_value=_completed()
            ) as run:
                updates = module.process_project("App.csproj")

        self.assertEqual(
            updates, [("Alpha", "2.0.0", "3.0.0"), ("Zeta", "1.0.0", "1.1.0")]
        )
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-2:], ["Alpha@3.0.0", "Zeta@1.1.0"])

    def test_returns_none_when_listing_fails(self):
        with mock.patch.object(
            module, "get_outdated_packages", side_effect=module.ListError("boom")
        ):
            self.assertIsNone(module.process_project("App.csproj"))

    def test_falls_back_to_one_package_at_a_time_when_the_group_fails(self):
        outdated = {"Alpha": ("1.0.0", "2.0.0"), "Beta": ("1.0.0", "1.1.0")}
        results = [
            _completed(returncode=1, stderr="conflict"),
            _completed(returncode=1, stderr="cannot edit"),
            _completed(),
        ]
        with mock.patch.object(module, "get_outdated_packages", return_value=outdated):
            with mock.patch.object(
                module.subprocess, "run", side_effect=results
            ) as run:
                updates = module.process_project("App.csproj")

        self.assertEqual(updates, [("Beta", "1.0.0", "1.1.0")])
        self.assertEqual(
            [call.args[0][5:] for call in run.call_args_list],
            [["Alpha@2.0.0", "Beta@1.1.0"], ["Alpha@2.0.0"], ["Beta@1.1.0"]],
        )

    def test_skips_packages_versioned_by_msbuild_properties(self):
        self.uses_property_version.return_value = True
        with mock.patch.object(
            module, "get_outdated_packages", return_value={"Alpha": ("1.0.0", "2.0.0")}
        ):
            with mock.patch.object(module.subprocess, "run") as run:
                self.assertEqual(module.process_project("App.csproj"), [])
        run.assert_not_called()


class TestMain(unittest.TestCase):
    def _main(self, results, argv=("App.csproj",)):
        with mock.patch.object(
            module, "process_project", side_effect=results
        ) as process:
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": "github_output"}):
                with mock.patch("builtins.open", mock.mock_open()) as open_file:
                    with mock.patch.object(sys, "argv", ["script", *argv]):
                        module.main()
        return open_file, process

    def test_writes_dep_updates_to_github_output(self):
        open_file, _ = self._main([[("Serilog", "4.0.0", "4.0.1")]])

        open_file.assert_called_once_with("github_output", "a")
        written = open_file().write.call_args.args[0]
        self.assertIn("dep_updates", written)
        self.assertIn("Serilog\t4.0.0\t4.0.1\tApp.csproj", written)

    def test_no_output_when_no_updates(self):
        open_file, _ = self._main([[]])
        open_file.assert_not_called()

    def test_reads_nul_delimited_projects_file_and_forwards_prerelease(self):
        with tempfile.NamedTemporaryFile(delete=False) as projects_file:
            projects_file.write(b"./a/A.csproj\0./b/B.fsproj\0")
        self.addCleanup(os.unlink, projects_file.name)

        argv = ["script", "--include-prerelease", "--projects-file", projects_file.name]
        with mock.patch.object(module, "process_project", return_value=[]) as process:
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(sys, "argv", argv):
                    module.main()

        self.assertEqual(
            [call.args for call in process.call_args_list],
            [("./a/A.csproj", True), ("./b/B.fsproj", True)],
        )

    def test_fails_when_no_project_can_be_listed(self):
        with self.assertRaises(SystemExit) as raised:
            self._main([None, None], argv=("A.csproj", "B.csproj"))
        self.assertEqual(raised.exception.code, 1)

    def test_continues_when_some_projects_can_be_listed(self):
        open_file, _ = self._main(
            [None, [("Serilog", "4.0.0", "4.0.1")]], argv=("A.csproj", "B.csproj")
        )
        self.assertIn(
            "Serilog\t4.0.0\t4.0.1\tB.csproj", open_file().write.call_args.args[0]
        )


if __name__ == "__main__":
    unittest.main()
