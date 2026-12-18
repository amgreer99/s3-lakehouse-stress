import os
import shutil
import socket
import subprocess
import sys
import time

import pytest


@pytest.fixture(scope="session")
def s3_endpoint():
    """A local in-memory S3 stand-in (moto). Proves logic only; its timings mean nothing."""
    exe = shutil.which("moto_server") or os.path.join(os.path.dirname(sys.executable), "moto_server")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([exe, "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION="us-east-1")
    for k in ("AWS_PROFILE", "AWS_SESSION_TOKEN"):
        os.environ.pop(k, None)
    url = f"http://127.0.0.1:{port}"
    import boto3
    for _ in range(100):
        try:
            cl = boto3.client("s3", endpoint_url=url)
            cl.create_bucket(Bucket="src-bucket")
            cl.create_bucket(Bucket="scratch-bucket")
            break
        except Exception:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("moto_server did not start")
    yield url
    proc.kill()


@pytest.fixture(scope="session")
def cfg(s3_endpoint, tmp_path_factory):
    from s3stress import config
    d = tmp_path_factory.mktemp("s3stress")
    (d / "config.toml").write_text(f"""
[client]
label = "test"
[s3]
endpoint_url = "{s3_endpoint}"
addressing_style = "path"
[s3.source]
bucket = "src-bucket"
prefix = "s3stress"
[s3.scratch]
bucket = "scratch-bucket"
prefix = "s3stress"
[dataset]
name = "t"
bulk_packets = 1
days = 2
[profiles.ops]
threads = 2
memory_limit = "1GB"
[limits]
max_concurrency = 8
""")
    return config.load(str(d / "config.toml"))
