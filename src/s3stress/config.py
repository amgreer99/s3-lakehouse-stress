"""Configuration: one TOML file, no secrets in it.

Credentials come from the standard AWS chain (environment variables, or a named profile in ~/.aws/credentials).
The config only names which profile to use for each bucket.
"""
import dataclasses
import os
import tomllib


class ConfigError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Bucket:
    bucket: str
    prefix: str                  # every key this tool touches in the bucket starts with prefix + "/"
    profile: str | None = None   # AWS profile for reads (and writes, for the scratch bucket)
    write_profile: str | None = None   # source bucket only: profile `generate` uses to write the dataset

    def key(self, *parts):
        return "/".join([self.prefix.strip("/")] + [str(p).strip("/") for p in parts if str(p) != ""])

    def url(self, *parts):
        return f"s3://{self.bucket}/{self.key(*parts)}"


@dataclasses.dataclass(frozen=True)
class Profile:
    """A client size. `ops` imitates the smaller operational host; `full` uses the whole machine."""
    name: str
    threads: int = 0             # 0 = all cores
    memory_limit: str = ""       # DuckDB memory_limit, e.g. "32GB"; "" = DuckDB default (80 % of RAM)
    cpus: int = 0                # pin the process to this many cores (0 = no pinning)


@dataclasses.dataclass(frozen=True)
class Config:
    path: str
    endpoint_url: str
    region: str
    addressing_style: str        # "path" or "virtual"
    ca_bundle: str
    verify_tls: bool
    source: Bucket
    scratch: Bucket
    dataset: dict
    work_dir: str
    results_dir: str
    profiles: dict
    limits: dict
    tools: dict
    catalog: dict = dataclasses.field(default_factory=dict)
    client_label: str = "unlabelled"   # where this client runs ("vm", "laptop"); stamped on every result row

    def profile(self, name):
        if name not in self.profiles:
            raise ConfigError(f"profile {name!r} is not defined in {self.path}; have {sorted(self.profiles)}")
        return self.profiles[name]

    @property
    def ducklake_postgres(self):
        """libpq connection string of the Postgres that holds DuckLake catalogs, or "" for a local DuckDB file."""
        return str(self.catalog.get("ducklake_postgres", "")).strip()

    @property
    def dataset_name(self):
        return self.dataset.get("name", "tlm")


DEFAULT_LIMITS = dict(
    stop_error_rate=0.02,        # a load step whose error rate passes this ends the sweep it belongs to
    max_concurrency=256,         # hard cap on parallel S3 requests from this client
    sample_interval_s=1.0,       # resource sampling period during every step
    work_dir_min_free_gb=5,      # a step refuses to start with less free space than this in work_dir
    scratch_budget_gb=0,         # space the operator allows under the scratch prefix; 0 = not told (S3 cannot report it)
    plateau_gain=0.05,           # ramp stops after two steps that each add less than this fraction of throughput
)


def load(path=None):
    path = path or os.environ.get("S3STRESS_CONFIG", "config.toml")
    if not os.path.exists(path):
        raise ConfigError(f"config file {path} not found. Copy config.example.toml to config.toml and edit it.")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    try:
        s3 = raw["s3"]
        src, scr = s3["source"], s3["scratch"]
    except KeyError as e:
        raise ConfigError(f"{path}: missing section or key {e}") from None
    for name, b in (("s3.source", src), ("s3.scratch", scr)):
        if not b.get("bucket") or not b.get("prefix", "").strip("/"):
            raise ConfigError(f"{path}: [{name}] needs both bucket and a non-empty prefix")
    if src["bucket"] == scr["bucket"] and src["prefix"].strip("/") == scr["prefix"].strip("/"):
        raise ConfigError(f"{path}: source and scratch must not be the same bucket and prefix")
    style = s3.get("addressing_style", "path")
    if style not in ("path", "virtual"):
        raise ConfigError(f"{path}: s3.addressing_style must be 'path' or 'virtual'")
    profiles = {n: Profile(name=n, **p) for n, p in raw.get("profiles", {}).items()}
    profiles.setdefault("full", Profile(name="full"))
    local = raw.get("local", {})
    base = os.path.dirname(os.path.abspath(path))
    return Config(
        path=path,
        endpoint_url=s3.get("endpoint_url", ""),
        region=s3.get("region", "us-east-1"),
        addressing_style=style,
        ca_bundle=s3.get("ca_bundle", ""),
        verify_tls=bool(s3.get("verify_tls", True)),
        source=Bucket(src["bucket"], src["prefix"].strip("/"), src.get("profile") or None, src.get("write_profile") or None),
        scratch=Bucket(scr["bucket"], scr["prefix"].strip("/"), scr.get("profile") or None),
        dataset=raw.get("dataset", {}),
        work_dir=os.path.join(base, local.get("work_dir", "work")),
        results_dir=os.path.join(base, local.get("results_dir", "results")),
        profiles=profiles,
        limits={**DEFAULT_LIMITS, **raw.get("limits", {})},
        tools=raw.get("tools", {}),
        catalog=raw.get("catalog", {}),
        client_label=str(raw.get("client", {}).get("label", "unlabelled")),
    )
