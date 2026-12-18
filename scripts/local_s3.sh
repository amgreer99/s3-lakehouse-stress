#!/usr/bin/env bash
# Start a local in-memory S3 stand-in for trying the tool without real S3. Logic only: its timings mean nothing.
# Usage: scripts/local_s3.sh [port]   then set endpoint_url = "http://127.0.0.1:<port>" and any dummy credentials.
set -euo pipefail
port="${1:-5555}"
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
moto_server -p "$port" &
pid=$!
sleep 2
python - "$port" <<'PY'
import sys, boto3
s3 = boto3.client("s3", endpoint_url=f"http://127.0.0.1:{sys.argv[1]}")
for b in ("s3-prelaunch", "s3-test-lakehouse"):
    s3.create_bucket(Bucket=b)
print("buckets ready: s3-prelaunch, s3-test-lakehouse")
PY
echo "local S3 stand-in on http://127.0.0.1:$port (pid $pid). Ctrl-C to stop."
wait "$pid"
