#!/usr/bin/env bash
set -euo pipefail

if cmp -s golang/test/go.mod go.mod; then
  echo "::error::Go dependency test mode did not update go.mod"
  exit 1
fi

if ! grep -q 'golang.org/x/text v' go.mod || grep -q 'golang.org/x/text v0.14.0' go.mod; then
  echo "::error::Go dependency test mode did not update golang.org/x/text"
  exit 1
fi

# The latest golang.org/x/text requires a newer Go version than the fixture.
if grep -qx 'go 1.21' go.mod; then
  echo "::error::Go dependency test mode did not raise the Go version in go.mod"
  exit 1
fi
