#!/bin/sh
# Fixed official core data only. Does not launch upstream services or evaluation.
set -eu
cd "$(dirname "$0")/.."
mkdir -p .local/data/enterprise-bench
target=.local/data/enterprise-bench/data.zip
url=https://raw.githubusercontent.com/devrev/enterprise-bench/c921345cb64f8045d70f79a3f99717008d68f366/artifacts/data.zip
if [ ! -f "$target" ]; then
    pending=$(mktemp .local/data/enterprise-bench/data.zip.part.XXXXXX)
    curl --fail --location --max-time 60 --max-filesize 8388608 --output "$pending" "$url"
    .venv/bin/python testbed/enterprise_bench/inspect_data.py "$pending" > /dev/null
    # Never publish an unverified/partial file or overwrite an existing target.
    mv -n "$pending" "$target"
    # Failed temporary downloads are retained; this script does not clean files.
fi
.venv/bin/python testbed/enterprise_bench/inspect_data.py "$target"
