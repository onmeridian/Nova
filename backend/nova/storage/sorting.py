"""Sorted lists that also work on a Cosmos DB without an index on the sorted field."""

from __future__ import annotations

from typing import Any, Callable

from pymongo.errors import OperationFailure


async def newest_first(find: Callable[[], Any], field: str, limit: int | None = None) -> list[dict]:
    """The documents of find(), highest `field` first.

    Cosmos DB refuses to sort on a field that has no index, and an index it could not create at
    startup is easy to miss. Then the documents are sorted here instead of the page failing.
    """
    try:
        return await find().sort(field, -1).to_list(length=limit)
    except OperationFailure:
        docs = await find().to_list(length=None)
    filled = sorted((doc for doc in docs if doc.get(field) is not None), key=lambda doc: _key(doc[field]), reverse=True)
    return (filled + [doc for doc in docs if doc.get(field) is None])[:limit]


def _key(value: Any) -> tuple[int, Any]:
    if isinstance(value, (int, float)):
        return 0, value
    return 1, value.isoformat() if hasattr(value, "isoformat") else str(value)
