"""Deleting scratch data. Everything goes through the guarded scratch handle, so nothing outside the prefix is touched.

  --run-id ID   that run's own objects (runs/ID/) and the private copies and warp prefixes it owns, with their catalogs
  --tmp         private copies (lake/tmp-*), warp prefixes (warp/*), their catalogs, and unfinished multipart uploads
                left by runs that were killed. Scenarios clean up in `finally`, which a killed process never reaches.
                Combine with --run-id to sweep one run only.
  --older-than  how long something must have been idle before --tmp or --run-id will delete it (default 6h; 0 turns
                the check off). A run still in progress, on this machine or another, keeps touching its copies, so
                they stay younger than the threshold and are left alone.
  --lake        the shared staged dataset copies and layouts (ask the person first)
  --all         everything under the scratch prefix

Without --yes it only counts.

Whose is it? Run ids may contain hyphens, so `tmp-<run id>-...` cannot be split by eye: "tmp-a-" is also the start
of run "a-2"'s copies. Ownership is therefore read from what the run wrote: `_owner.json` in the copy's prefix and
a JSON comment on the Postgres schema. Something with no owner record is never matched by --run-id; only an
unscoped --tmp removes it, and only once it is old enough.

How old is it? The newest of: the last-modified time of any object in the prefix, the catalog's last DuckLake
snapshot time (Postgres), and the modification time of its local catalog files. If an age cannot be read, the item
is treated as in use.
"""
import datetime as dt
import glob
import json
import os
import re

from . import duck, lake
from . import s3 as s3mod

LOCAL_SUFFIXES = (".ducklake.wal", ".ducklake", "-iceberg.db")


def parse_age(text):
    """'6h', '30m', '2d', '90s' or '0' -> seconds."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", str(text))
    if not m:
        raise ValueError(f"cannot read age {text!r}: use for example 6h, 30m, 2d or 0")
    return float(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "": 1}[m.group(2)]


def _subprefixes(sc, base):
    out = []
    for page in sc.cl.get_paginator("list_objects_v2").paginate(Bucket=sc.bucket, Prefix=base, Delimiter="/"):
        out += [cp["Prefix"] for cp in page.get("CommonPrefixes", [])]
    return out


def _s3_items(sc):
    """Private prefixes in the bucket: {prefix: dict(kind, name, run_id, last, keys)}."""
    items = {}
    for kind, base, start in (("copy", sc.key("lake") + "/", "tmp-"), ("warp", sc.key("warp") + "/", "")):
        for pfx in _subprefixes(sc, base + start):
            last, keys = None, []
            for page in sc.cl.get_paginator("list_objects_v2").paginate(Bucket=sc.bucket, Prefix=pfx):
                for o in page.get("Contents", []):
                    keys.append((o["Key"], o["Size"]))
                    last = o["LastModified"] if last is None or o["LastModified"] > last else last
            owner = lake.read_json(sc, pfx + "_owner.json") or {}
            items[pfx] = dict(kind=kind, name=pfx[len(base):].strip("/"), run_id=owner.get("run_id"), last=last, keys=keys)
    return items


def _pg_items(cfg):
    """Private catalogs in Postgres: ({schema: dict(name, run_id, last)}, connection)."""
    if not cfg.ducklake_postgres:
        return {}, None
    con = duck.duckdb.connect()
    lake._pg_admin(con, cfg)
    con.execute("SET TimeZone = 'UTC'")
    rows = con.execute("""SELECT * FROM postgres_query('pgadmin', $$
        SELECT n.nspname, obj_description(n.oid, 'pg_namespace') FROM pg_namespace n
        WHERE n.nspname ~ '^s3s_[0-9a-f]{8}_tmp_' $$)""").fetchall()
    out = {}
    for schema, comment in rows:
        try:
            tag = json.loads(comment) if comment else {}
        except ValueError:
            tag = {}
        try:
            last = con.execute(f"""SELECT * FROM postgres_query('pgadmin', $$
                SELECT max(snapshot_time) FROM "{schema}".ducklake_snapshot $$)""").fetchall()[0][0]
        except Exception:
            last = None                        # unreadable: treated as in use
        out[schema] = dict(name=tag.get("variant"), run_id=tag.get("run_id"), last=last)
    return out, con


def _local_items(cfg):
    """Local catalog files of private copies: {path: dict(name, last)}."""
    out = {}
    for path in glob.glob(os.path.join(cfg.work_dir, "catalogs", "tmp-*")):
        base = os.path.basename(path)
        name = next((base[:-len(sfx)] for sfx in LOCAL_SUFFIXES if base.endswith(sfx)), base)
        out[path] = dict(name=name, last=dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc))
    return out


def _multipart(sc, cutoff):
    """Unfinished multipart uploads under the scratch prefix started before the cutoff: invisible in listings, but
    they hold space."""
    out = []
    try:
        for page in sc.cl.get_paginator("list_multipart_uploads").paginate(Bucket=sc.bucket, Prefix=sc.cfg.scratch.prefix + "/"):
            out += [(u["Key"], u["UploadId"]) for u in page.get("Uploads", []) if cutoff is None or u["Initiated"] <= cutoff]
    except Exception as e:
        print(f"could not list unfinished multipart uploads ({type(e).__name__}); skipping them")
    return out


def _aware(t):
    return t if t is None or t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def cleanup(cfg, run_id=None, tmp=False, lake_area=False, everything=False, yes=False, older_than="6h", log=print):
    sc = s3mod.Scratch(cfg)
    age = parse_age(older_than)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age) if age > 0 else None
    whole = []                                   # prefixes deleted outright (no ownership or age question)
    if everything:
        whole = [cfg.scratch.prefix.rstrip("/") + "/"]
    elif lake_area:
        whole = [sc.key("lake") + "/"]
    if run_id and not everything:
        whole.append(sc.key("runs", run_id) + "/")
    sweep = tmp or bool(run_id) or everything or lake_area
    s3_items = _s3_items(sc) if sweep else {}
    pg_items, con = _pg_items(cfg) if sweep else ({}, None)
    local = _local_items(cfg) if sweep else {}

    # Who owns each private copy: its own record, else the record on its catalog.
    owner = {i["name"]: i["run_id"] for i in s3_items.values() if i["run_id"]}
    for i in pg_items.values():
        if i["name"] and i["run_id"]:
            owner.setdefault(i["name"], i["run_id"])
    # Last activity per copy, across the bucket, the catalog and local files. None anywhere = unknown = in use.
    last, unknown = {}, set()
    for i in list(s3_items.values()) + [dict(name=v["name"], last=v["last"]) for v in pg_items.values()] + list(local.values()):
        n, t = i["name"], _aware(i["last"])
        if n is None:
            continue
        if t is None:
            unknown.add(n)
        elif n not in last or t > last[n]:
            last[n] = t

    def wanted(name):
        """(delete?, why not)."""
        if everything or (lake_area and name is not None):
            return True, ""
        if name is None:
            return False, "no owner record"
        if run_id and owner.get(name) != run_id:
            return False, "another run's" if owner.get(name) else "no owner record"
        if cutoff is not None and (name in unknown or last.get(name) is None or last[name] > cutoff):
            return False, f"active in the last {older_than}"
        return True, ""

    kept = {}
    todo_s3, todo_pg, todo_local = [], [], []
    for pfx, i in s3_items.items():
        ok, why = wanted(i["name"]) if not (lake_area and i["kind"] == "warp") else (False, "not part of the lake area")
        (todo_s3.append((pfx, i)) if ok else kept.setdefault(why, []).append(pfx))
    for schema, i in pg_items.items():
        if i["name"] is None and not everything:           # a schema that does not say what it is
            ok, why = (run_id is None and tmp and cutoff is not None and i["last"] is not None and _aware(i["last"]) <= cutoff) \
                or (run_id is None and tmp and cutoff is None), "no owner record"
        else:
            ok, why = wanted(i["name"])
        (todo_pg.append(schema) if ok else kept.setdefault(why, []).append(schema))
    for path, i in local.items():
        ok, why = wanted(i["name"])
        (todo_local.append(path) if ok else kept.setdefault(why, []).append(path))
    uploads = _multipart(sc, cutoff) if (tmp and not run_id) or everything else []

    total = 0
    for pfx in whole:
        keys = sc.list(pfx, with_size=True)
        log(f"s3://{sc.bucket}/{pfx}: {len(keys):,} objects, {sum(s for _, s in keys) / 1e9:.3f} GB")
        if yes:
            total += sc.delete_keys([k for k, _ in keys])
    covered = tuple(whole)
    for pfx, i in todo_s3:
        if pfx.startswith(covered) and covered:
            continue
        log(f"s3://{sc.bucket}/{pfx}: {len(i['keys']):,} objects, {sum(s for _, s in i['keys']) / 1e9:.3f} GB "
            f"(owner {i['run_id'] or 'unknown'})")
        if yes:
            total += sc.delete_keys([k for k, _ in i["keys"]])
    log(f"to remove: {len(todo_s3)} private prefixes, {len(todo_local)} local catalog files, {len(todo_pg)} Postgres schemas, "
        f"{len(uploads)} unfinished multipart uploads")
    for why, things in sorted(kept.items()):
        log(f"left alone ({why}): {len(things)}" + (f", for example {things[0]}" if things else ""))
    if not yes:
        log("nothing deleted. Add --yes to delete them.")
    else:
        for key, uid in uploads:
            sc.cl.abort_multipart_upload(Bucket=sc.bucket, Key=sc.check(key), UploadId=uid)
        for path in todo_local:
            os.remove(path)
        for schema in todo_pg:
            con.execute(f"""CALL postgres_execute('pgadmin', 'DROP SCHEMA IF EXISTS "{schema}" CASCADE')""")
        log(f"deleted {total:,} objects, {len(todo_local)} local catalog files, {len(todo_pg)} Postgres schemas; "
            f"aborted {len(uploads)} multipart uploads")
    if con is not None:
        con.close()
    return dict(objects=total, prefixes=[p for p, _ in todo_s3], schemas=todo_pg, local=todo_local, uploads=len(uploads),
                kept=kept)
