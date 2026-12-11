"""History endpoint.

GET /api/v1/history — paginated review history (most recent first)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.schemas.common import ErrorResponse, PaginatedResponse
from app.schemas.review import ReviewSummary
from app.services.persistence import PersistenceError, ReviewRepository

logger = logging.getLogger(__name__)
router = APIRouter(tags=["history"])


@router.get(
    "/history",
    response_model=PaginatedResponse[ReviewSummary],
    status_code=status.HTTP_200_OK,
    responses={
        503: {"model": ErrorResponse, "description": "MongoDB persistence unavailable"},
    },
    summary="List review history",
    description="Returns a paginated list of past reviews from MongoDB, most recent first.",
)
async def list_history(
    request: Request,
    page: Annotated[int, Query(ge=1, description="Page number (1-indexed).")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="Results per page.")] = 20,
) -> PaginatedResponse[ReviewSummary]:
    """Fetch paginated review history from MongoDB."""
    mongo_db = getattr(request.app.state, "mongo_db", None)
    if mongo_db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "detail": "MongoDB is not connected; review history is unavailable.",
                "code": "SERVICE_UNAVAILABLE",
            },
        )

    try:
        repo = ReviewRepository(mongo_db)
        return await asyncio.to_thread(repo.list_paginated, page, page_size)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "detail": "Failed to query review history from MongoDB.",
                "code": "SERVICE_UNAVAILABLE",
            },
        ) from exc
