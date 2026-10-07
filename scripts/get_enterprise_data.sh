#!/bin/sh
# Fixed official core data only. Does not launch upstream services or evaluation.
set -eu
cd "$(dirname "$0")/.."
mkdir -p .local/data/enterprise-bench
target=.local/data/enterprise-bench/data.zip
url=https://raw.githubusercontent.com/devrev/enterprise-bench/c921345cb64f8045d70f79a3f99717008d68f366/artifacts/data.zip
if [ ! -f "$target" ]; then
    curl --fail --location --max-time 60 --max-filesize 8388608 --output "$target" "$url"
fi
.venv/bin/python testbed/enterprise_bench/inspect_data.py "$target"
