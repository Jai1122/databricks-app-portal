"""Genie ids: 32 lowercase hex chars, time-ordered so sorting by id keeps creation order."""
import secrets
import time

_last_ms = 0
_counter = 0


def new_id() -> str:
    global _last_ms, _counter
    ms = int(time.time() * 1000)
    if ms == _last_ms:
        _counter += 1
    else:
        _last_ms, _counter = ms, 0
    # 12 hex ms timestamp + 4 hex counter (keeps order within one ms) + 16 hex random
    value = f"{ms:012x}{_counter:04x}{secrets.token_hex(8)}"
    assert value != "0" * 32
    return value
