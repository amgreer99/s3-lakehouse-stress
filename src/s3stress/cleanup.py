"""Deleting scratch data. Everything goes through the guarded scratch handle, so nothing outside the prefix is touched.

  --run-id ID   that run's own objects (runs/ID/) and every private copy it made (lake/tmp-ID-*), with their catalogs
  --tmp         every private copy of every run (lake/tmp-*), their catalogs, and unfinished multipart uploads.
                Use it after a crash, a kill or a power loss: scenarios clean up in `finally`, which a killed
                process never reaches.
  --lake        the shared staged dataset copies and layouts (ask the person first)
  --all         everything under the scratch prefix

Without --yes it only counts. Catalogs are the local files in work_dir/catalogs and, with a Postgres catalog, the
schemas named s3s_<hash>_tmp_... .
"""
import glob
import os

from . import duck, lake
from . import s3 as s3mod


def _tmp_variants(sc, run_id=None):
    """Names of private variants in the bucket (lake/tmp-...), optionally one run's."""
    base = sc.key("lake") + "/"
    start = f"tmp-{run_id}-" if run_id else "tmp-"
    names = set()
    pager = sc.cl.get_paginator("list_objects_v2")
    for page in pager.paginate(Bucket=sc.bucket, Prefix=base + start, Delimiter="/"):
        for cp in page.get("CommonPrefixes", []):
            names.add(cp["Prefix"][len(base):].strip("/"))
    return sorted(names)


def _local_catalogs(cfg, run_id=None):
    start = f"tmp-{run_id}-" if run_id else "tmp-"
    return sorted(glob.glob(os.path.join(cfg.work_dir, "catalogs", start + "*")))


def _pg_schemas(cfg, run_id=None):
    """Postgres schemas of private variants. A schema is s3s_<8 hex>_<name, lower-cased, non-alphanumerics as _>."""
    if not cfg.ducklake_postgres:
        return [], None
    con = duck.duckdb.connect()
    lake._pg_admin(con, cfg)
    rows = con.execute("SELECT * FROM postgres_query('pgadmin', $$ SELECT nspname FROM pg_namespace "
                       "WHERE nspname ~ '^s3s_[0-9a-f]{8}_tmp_' $$)").fetchall()
    names = sorted(r[0] for r in rows)
    if run_id:
        import re
        want = "tmp_" + re.sub(r"[^a-z0-9]+", "_", run_id.lower())
        names = [n for n in names if n[13:].startswith(want[:40])]
    return names, con


def _multipart(sc):
    """Unfinished multipart uploads under the scratch prefix: invisible in listings, but they hold space."""
    out = []
    try:
        pager = sc.cl.get_paginator("list_multipart_uploads")
        for page in pager.paginate(Bucket=sc.bucket, Prefix=sc.cfg.scratch.prefix + "/"):
            out += [(u["Key"], u["UploadId"]) for u in page.get("Uploads", [])]
    except Exception as e:
        print(f"could not list unfinished multipart uploads ({type(e).__name__}); skipping them")
    return out


def cleanup(cfg, run_id=None, tmp=False, lake_area=False, everything=False, yes=False, log=print):
    sc = s3mod.Scratch(cfg)
    prefixes, variants, uploads = [], [], []
    if everything:
        prefixes = [cfg.scratch.prefix.rstrip("/") + "/"]
        tmp = True
    elif lake_area:
        prefixes = [sc.key("lake") + "/"]
        tmp = True
    if run_id:
        prefixes.append(sc.key("runs", run_id) + "/")
        variants = _tmp_variants(sc, run_id)
    if tmp:
        variants = _tmp_variants(sc)
        uploads = _multipart(sc)
    scope = None if tmp else run_id
    locals_ = _local_catalogs(cfg, scope)
    schemas, con = _pg_schemas(cfg, scope)
    if not (everything or lake_area):
        prefixes += [lake.vroot(sc, v) + "/" for v in variants]
    total = 0
    for pfx in prefixes:
        keys = sc.list(pfx, with_size=True)
        log(f"s3://{sc.bucket}/{pfx}: {len(keys):,} objects, {sum(s for _, s in keys) / 1e9:.3f} GB")
        if yes:
            total += sc.delete_keys([k for k, _ in keys])
    log(f"private copies: {len(variants)}; local catalog files: {len(locals_)}; Postgres schemas: {len(schemas)}; "
        f"unfinished multipart uploads: {len(uploads)}")
    if not yes:
        log("nothing deleted. Add --yes to delete them.")
    else:
        for key, uid in uploads:
            sc.cl.abort_multipart_upload(Bucket=sc.bucket, Key=sc.check(key), UploadId=uid)
        for path in locals_:
            os.remove(path)
        for name in schemas:
            con.execute(f"""CALL postgres_execute('pgadmin', 'DROP SCHEMA IF EXISTS "{name}" CASCADE')""")
        log(f"deleted {total:,} objects, {len(locals_)} local catalog files, {len(schemas)} Postgres schemas; "
            f"aborted {len(uploads)} multipart uploads")
    if con is not None:
        con.close()
    return dict(objects=total, variants=variants, schemas=schemas, local=locals_, uploads=len(uploads))
