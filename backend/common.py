"""Small helpers shared by the routers."""
import re

from fastapi import HTTPException

NAME_RE = re.compile(r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$")


def parse_name(name: str) -> tuple[str, str, str]:
    """Validate 'catalog.schema.table' — user input never goes into SQL unchecked."""
    if not NAME_RE.match(name):
        raise HTTPException(400, f"'{name}' must be catalog.schema.table")
    cat, sch, tbl = name.split(".")
    return cat, sch, tbl
