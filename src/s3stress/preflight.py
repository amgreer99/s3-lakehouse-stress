"""Checks that must pass before anything runs. Each failure says what to fix."""
import shutil
import time

import botocore.exceptions

from . import dataset as ds
from . import s3 as s3mod


def _err(e):
    if isinstance(e, botocore.exceptions.ClientError):
        c = e.response.get("Error", {})
        return f"{c.get('Code')}: {c.get('Message')}"
    return f"{type(e).__name__}: {e}"


def scratch_need_gb(dataset_gb, days=270):
    """Peak scratch space the shipped plans need for a dataset of this size, by arithmetic from the plan files:
    the staged copy (1x), seven 30-day strategy variants (about 1.2x their share each, small files compress worse),
    four 3-day small-file variants (about 1.6x their share on average), then 20 % for maintenance peaks, where a
    compaction briefly holds old and new files together."""
    per_day = dataset_gb / max(1, days)
    return (dataset_gb + 7 * min(30, days) * per_day * 1.2 + 4 * min(3, days) * per_day * 1.6) * 1.2


def preflight(cfg, log=print):
    ok = True

    def check(name, fn, fix):
        nonlocal ok
        try:
            detail = fn()
            tag = "WARN" if str(detail or "").startswith("NOT CHECKED") else "PASS"     # a warning does not fail preflight
            log(f"  {tag}  {name}" + (f": {detail}" if detail else ""))
            return True
        except Exception as e:
            ok = False
            log(f"  FAIL  {name}: {_err(e)}\n        fix: {fix}")
            return False

    log(f"client label: {cfg.client_label}")
    log(f"endpoint: {cfg.endpoint_url or 'public AWS'} ({cfg.addressing_style}-style), region {cfg.region}")
    log(f"source:  {cfg.source.url()}  (read only; only `generate` writes here)")
    log(f"scratch: {cfg.scratch.url()}  (all test writes and deletes stay under this prefix)")

    def creds():
        k, _, tok = s3mod.credentials(cfg, cfg.scratch.profile)
        return f"access key ...{k[-4:]}" + (" with a session token (it may expire during a long run)" if tok else "")
    check("credentials found", creds, "export AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or set profile names in config.toml")

    src = s3mod.source_reader(cfg)

    def src_list():
        r = src.list_objects_v2(Bucket=cfg.source.bucket, Prefix=cfg.source.prefix + "/", MaxKeys=5)
        return f"{r.get('KeyCount', 0)} key(s) seen under the prefix"
    check("list source bucket", src_list, "check endpoint_url, addressing_style, ca_bundle and read permission on the source bucket")

    def dataset():
        m = ds.read_manifest(src, cfg)
        if not m:
            raise RuntimeError(f"no dataset named {cfg.dataset_name!r} yet")
        return f"{m['days']} days, {m['files']:,} files, {m['rows']:,} rows, {m['bytes'] / 1e9:.2f} GB"
    check("dataset present in source", dataset, "run `s3stress generate` first (step 1); tests cannot run without it")

    sc = s3mod.Scratch(cfg)
    probe = sc.key("preflight", f"probe-{int(time.time())}")

    def rw():
        sc.put(probe, b"s3stress")
        if sc.get(probe) != b"s3stress":
            raise RuntimeError("read back different bytes")
        sc.delete_keys([probe])
        return "put, get, delete"
    check("write, read and delete in scratch", rw, "the scratch profile needs PutObject, GetObject, DeleteObject and ListBucket")

    def copy():
        m = ds.read_manifest(src, cfg)
        if not m:
            raise RuntimeError("no dataset to copy from")
        sc.copy_from_source(f"{ds.root(cfg)}/manifest.json", probe + "-copy")
        sc.delete_keys([probe + "-copy"])
        return "server-side copy works"
    check("copy source to scratch", copy, "the scratch credentials also need GetObject on the source bucket")

    def versioning():
        v = sc.cl.get_bucket_versioning(Bucket=sc.bucket).get("Status", "Off")
        if v == "Enabled":
            return "ENABLED: deleted objects keep using space as old versions. Add a lifecycle rule or tell the operator"
        return v
    check("scratch bucket versioning", versioning, "not fatal; needs GetBucketVersioning to check")

    def guard():
        try:
            sc.put("outside-prefix-probe", b"x")
        except s3mod.GuardError:
            return "writes outside the scratch prefix are refused"
        raise RuntimeError("guard did not refuse a write outside the prefix")
    check("guard rail", guard, "this is a bug in the harness; do not run")

    def duck():
        from . import duck as d
        con = d.connect(cfg, extensions=d.EXTENSIONS)
        v = con.execute("SELECT version()").fetchall()[0][0]
        n = con.execute(f"SELECT count(*) FROM glob('{cfg.scratch.url()}/**')").fetchall()[0][0]
        return f"DuckDB {v} with httpfs, ducklake, avro, iceberg; sees {n} scratch object(s)"
    check("DuckDB reaches the bucket", duck, "install extensions (pip install '.[offline-ext]' if the host cannot reach "
          "extensions.duckdb.org); for TLS errors set s3.ca_bundle")

    def disk():
        import os
        os.makedirs(cfg.work_dir, exist_ok=True)
        free = shutil.disk_usage(cfg.work_dir).free / 2**30
        need = float(cfg.limits.get("work_dir_min_free_gb", 5))
        if free < need:
            raise RuntimeError(f"{free:.1f} GiB free in {cfg.work_dir}, below [limits] work_dir_min_free_gb = {need:g}")
        return f"{free:.0f} GiB free in {cfg.work_dir} (at least {need:g} required; DuckDB spills here on large sorts)"
    check("local work directory", disk, "free space, or set [local] work_dir to a path on a larger fast local disk")

    def space():
        """S3 has no call for free space. Compare what the plans need [arithmetic] with what the operator allows."""
        man = ds.read_manifest(s3mod.source_reader(cfg), cfg) or {}
        data_gb = float(man.get("bytes", 0)) / 1e9
        need = scratch_need_gb(data_gb, int(man.get("days") or 270))
        budget = float(cfg.limits.get("scratch_budget_gb", 0))
        if not budget:
            return (f"NOT CHECKED: [limits] scratch_budget_gb is not set. The plans need about {need:.1f} GB of scratch at "
                    f"the peak for a {data_gb:.2f} GB dataset [arithmetic]. S3 cannot report free space, so nothing stops "
                    f"a run from filling the bucket: set scratch_budget_gb to the bucket quota (see config.example.toml)")
        used = sum(sz for _, sz in s3mod.Scratch(cfg).list(cfg.scratch.prefix + "/", with_size=True)) / 1e9
        if used + need > budget:
            raise RuntimeError(f"scratch holds {used:.1f} GB and the plans need about {need:.0f} GB more at the peak "
                               f"[arithmetic], over the {budget:g} GB budget")
        return f"{used:.1f} GB used + about {need:.0f} GB needed [arithmetic] fits the {budget:g} GB budget"
    check("scratch space", space, "clean up (`s3stress cleanup --tmp`, then --lake if finished), stage fewer days in "
                                  "02-layouts-build.toml, or ask the operator for more space")
    log("preflight " + ("passed" if ok else "FAILED"))
    return ok
