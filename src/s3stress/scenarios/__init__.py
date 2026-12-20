"""Scenario registry. A scenario is a function (run, params) that writes records through run.record()."""
REGISTRY = {}


def scenario(name, doc):
    def deco(fn):
        fn.scenario_name = name
        fn.scenario_doc = doc
        REGISTRY[name] = fn
        return fn
    return deco


def load_all():
    from . import raw, layouts, maintenance, ingest, scaling, warp   # noqa: F401  (importing registers them)
    return REGISTRY
