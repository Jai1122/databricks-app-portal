"""Canonical form of a Genie Agents API definition: sorted the way the API requires, empties removed."""
import copy
import hashlib
import json


def _prune(obj):
    if isinstance(obj, dict):
        out = {k: _prune(v) for k, v in obj.items()}
        return {k: v for k, v in out.items() if v not in ("", [], {}, None)}
    if isinstance(obj, list):
        return [_prune(v) for v in obj]
    return obj


def _sort_lists(obj, path=""):
    if isinstance(obj, dict):
        return {k: _sort_lists(v, f"{path}.{k}" if path else k) for k, v in obj.items()}
    if isinstance(obj, list):
        items = [_sort_lists(v, path) for v in obj]
        if not items or not isinstance(items[0], dict):
            return items
        if path == "resources.tables":
            return sorted(items, key=lambda t: t["identifier"])
        if path.endswith("column_configs"):
            return sorted(items, key=lambda c: c["column"])
        if path == "resources.volumes":
            return sorted(items, key=lambda v: v["path"])
        if path == "resources.sql_functions":
            return sorted(items, key=lambda f: (f["id"], f["identifier"]))
        if path == "resources.mcp_connections":
            return sorted(items, key=lambda m: m["mcp_connection"])
        if path == "benchmarks.questions":
            return sorted(items, key=lambda q: q["id"], reverse=True)
        if "id" in items[0]:
            return sorted(items, key=lambda x: x["id"])
        return items
    return obj


def canonicalize(definition: dict) -> dict:
    return _sort_lists(_prune(copy.deepcopy(definition)))


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def definition_hash(definition: dict) -> str:
    return hashlib.sha256(canonical_json(canonicalize(definition)).encode()).hexdigest()


def diff_paths(a, b, path="") -> list[str]:
    """Human-readable list of differing paths (values not printed: keeps output free of content)."""
    if type(a) is not type(b):
        return [f"{path}: type {type(a).__name__} -> {type(b).__name__}"]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else k
            if k not in a:
                out.append(f"{p}: added by server")
            elif k not in b:
                out.append(f"{p}: removed by server")
            else:
                out += diff_paths(a[k], b[k], p)
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} -> {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff_paths(x, y, f"{path}[{i}]")
        return out
    return [] if a == b else [f"{path}: value changed"]
