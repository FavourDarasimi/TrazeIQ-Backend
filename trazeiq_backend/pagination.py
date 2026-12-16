"""Shared page/page_size parsing and response metadata."""

import math

from rest_framework import serializers

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def parse_pagination(
    query,
    *,
    default_page_size: int = DEFAULT_PAGE_SIZE,
    max_page_size: int = MAX_PAGE_SIZE,
) -> tuple[int, int]:
    """Parse ``page``/``page_size``, raising DRF validation on bad values."""
    errors: dict[str, str] = {}
    try:
        page = int(query.get("page", "1"))
        if page < 1:
            errors["page"] = "Must be a positive integer."
    except (TypeError, ValueError):
        errors["page"] = "Must be a positive integer."
    try:
        page_size = int(query.get("page_size", str(default_page_size)))
        if not 1 <= page_size <= max_page_size:
            errors["page_size"] = (
                f"Must be an integer between 1 and {max_page_size}."
            )
    except (TypeError, ValueError):
        errors["page_size"] = (
            f"Must be an integer between 1 and {max_page_size}."
        )
    if errors:
        raise serializers.ValidationError(errors)
    return page, page_size


def pagination_payload(page: int, page_size: int, total: int) -> dict:
    start = (page - 1) * page_size
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": math.ceil(total / page_size),
        "has_next": start + page_size < total,
        "has_previous": page > 1,
    }
