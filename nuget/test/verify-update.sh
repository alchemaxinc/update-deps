#!/usr/bin/env bash
set -euo pipefail

project_path="${NUGET_PROJECT_PATH:-wrapper/Wrapper.csproj}"
if grep -q 'Include="Newtonsoft.Json" Version="12.0.1"' "$project_path"; then
  echo "::error::Newtonsoft.Json was not updated in $project_path"
  exit 1
fi
grep -q 'Include="Newtonsoft.Json"' "$project_path"
dotnet restore "$project_path" > /dev/null
