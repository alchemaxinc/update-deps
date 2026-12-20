# Update NuGet Dependencies :package:

This GitHub Action updates NuGet package references in .NET projects. It creates
a pull request with the changes.

> [!IMPORTANT]
> The action uses the `dotnet package list` and `dotnet package update`
> commands. These commands need the .NET 10 SDK or later. If the repository has
> a `global.json`, the action installs the SDK version that it selects, so
> `global.json` must allow .NET 10 or later.

> [!NOTE]
> The action updates every top-level `PackageReference` to the latest stable
> version on the configured NuGet sources. This includes new major versions, so
> review these changes. With central package management, the SDK updates
> `Directory.Packages.props` instead of the project files.

## :rocket: Usage

```yaml
name: Update NuGet Dependencies
on:
  schedule:
    - cron: '0 2 * * 1' # Run every Monday at 2 AM
  workflow_dispatch: # Allow manual trigger

jobs:
  update-dependencies:
    runs-on: ubuntu-latest
    steps:
      - name: Update NuGet Dependencies
        uses: alchemaxinc/update-deps/nuget@v2.13.1
        with:
          token: ${{ github.token }}
          base-branch: 'main'
```

## :gear: Inputs

| Input                | Description                                                 | Required           | Default                     |
| -------------------- | ----------------------------------------------------------- | ------------------ | --------------------------- |
| `base-branch`        | Base branch for the pull request                            | :white_check_mark: | -                           |
| `token`              | GitHub token for authentication                             | :x:                | `${{ github.token }}`       |
| `branch-prefix`      | Prefix for the update branch                                | :x:                | `update-dependencies`       |
| `pr-title`           | Title of the pull request                                   | :x:                | `Update NuGet Dependencies` |
| `commit-message`     | Commit message for the update                               | :x:                | `Update NuGet dependencies` |
| `app-slug`           | GitHub App slug for commit attribution                      | :x:                | -                           |
| `auto-merge`         | Enable automatic pull request merge                         | :x:                | `false`                     |
| `merge-method`       | Merge method: `merge`, `squash`, or `rebase`                | :x:                | `merge`                     |
| `skip-if-pr-exists`  | Skip a new pull request when one with the same title exists | :x:                | `false`                     |
| `dotnet-version`     | .NET SDK version to install when there is no `global.json`  | :x:                | `10.x`                      |
| `include-prerelease` | Consider prerelease package versions                        | :x:                | `false`                     |
| `dry-run`            | Run without creating a pull request                         | :x:                | `false`                     |

## :mag: How It Works

The action finds `.csproj`, `.fsproj`, and `.vbproj` files outside `bin/` and
`obj/` directories. For each project, it runs
`dotnet package list --outdated --format json` to find top-level packages with a
newer version. Then it runs `dotnet package update` for each package with the
exact new version.

The action skips these packages with a warning:

- Version ranges and floating versions, such as `[1.0, 2.0)` and `1.*`.
- Versions that come from an MSBuild property, such as `$(PackageVersion)`.
- Packages with a different version for each target framework.
- Packages declared in imported files, such as `Directory.Build.props`. The
  SDK cannot edit these files.

If the action cannot list the packages of a project, for example because a
restore fails, it reports the reason and continues with the other projects. If
it cannot list the packages of any project, the step fails.

The pull request includes the changed project files, `Directory.Packages.props`
files, and `packages.lock.json` files next to the projects.

## :warning: Prerequisites

- Use the .NET 10 SDK or later. Set it in `global.json` or with
  `dotnet-version`.
- Give the action write permissions to create branches and pull requests.
- The action finds and updates all .NET projects in the repository.
