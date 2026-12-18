"""boto3 access with guard rails.

Every write and delete the harness makes goes through `Scratch`, which refuses keys outside the scratch prefix.
The source bucket is only written by `generate`, through `source_writer()`.
"""
import concurrent.futures as cf

import boto3
import botocore.config


class GuardError(Exception):
    pass


def session(cfg, profile=None):
    return boto3.Session(profile_name=profile or None, region_name=cfg.region)


def client(cfg, profile=None, pool=64, retries=3):
    bc = botocore.config.Config(
        s3={"addressing_style": cfg.addressing_style},
        max_pool_connections=pool,
        retries={"max_attempts": retries, "mode": "standard"},
        connect_timeout=10, read_timeout=120,
        # Old S3-compatible servers reject the newer default checksum trailers; only send them when required.
        request_checksum_calculation="when_required", response_checksum_validation="when_required",
    )
    verify = (cfg.ca_bundle or True) if cfg.verify_tls else False
    return session(cfg, profile).client("s3", endpoint_url=cfg.endpoint_url or None, config=bc, verify=verify)


def credentials(cfg, profile=None):
    c = session(cfg, profile).get_credentials()
    if c is None:
        raise GuardError("no AWS credentials found (set AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY or a profile)")
    f = c.get_frozen_credentials()
    return f.access_key, f.secret_key, f.token


def list_keys(cl, bucket, prefix, with_size=False):
    """Every key under prefix (paginated)."""
    out = []
    for page in cl.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            out.append((o["Key"], o["Size"]) if with_size else o["Key"])
    return out


class Scratch:
    """Guarded handle on the scratch bucket."""

    def __init__(self, cfg, pool=64, retries=3):
        self.cfg = cfg
        self.b = cfg.scratch
        self.bucket = self.b.bucket
        self.cl = client(cfg, self.b.profile, pool=pool, retries=retries)

    def check(self, key):
        root = self.b.prefix + "/"
        if not key.startswith(root) or ".." in key:
            raise GuardError(f"refusing to touch s3://{self.bucket}/{key}: outside the scratch prefix {root}")
        return key

    def key(self, *parts):
        return self.check(self.b.key(*parts))

    def url(self, *parts):
        return f"s3://{self.bucket}/{self.key(*parts)}"

    def put(self, key, body):
        self.cl.put_object(Bucket=self.bucket, Key=self.check(key), Body=body)

    def get(self, key):
        return self.cl.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def list(self, prefix, with_size=False):
        return list_keys(self.cl, self.bucket, self.check(prefix), with_size)

    def delete_keys(self, keys, workers=8):
        """Batch delete (1,000 keys a request). Returns the number deleted."""
        keys = [self.check(k) for k in keys]
        chunks = [keys[i:i + 1000] for i in range(0, len(keys), 1000)]

        def one(chunk):
            r = self.cl.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True})
            errs = r.get("Errors", [])
            if errs:
                raise RuntimeError(f"delete failed for {len(errs)} keys, first: {errs[0]}")
            return len(chunk)
        if not chunks:
            return 0
        with cf.ThreadPoolExecutor(workers) as ex:
            return sum(ex.map(one, chunks))

    def delete_prefix(self, prefix, workers=8):
        if not prefix.endswith("/"):
            prefix += "/"
        return self.delete_keys(self.list(prefix), workers)

    def copy_from_source(self, src_key, dst_key):
        self.cl.copy({"Bucket": self.cfg.source.bucket, "Key": src_key}, self.bucket, self.check(dst_key))


def source_reader(cfg, pool=64):
    return client(cfg, cfg.source.profile, pool=pool)


def source_writer(cfg, pool=64):
    """Only `generate` calls this."""
    return client(cfg, cfg.source.write_profile or cfg.source.profile, pool=pool)
