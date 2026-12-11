"""Persistence layer — MongoDB review repository.

Stores and retrieves single-reviewer and multi-agent ReviewResponse records
in the existing MongoDB collection using PyMongo.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.schemas.common import FindingCounts, PaginatedResponse
from app.schemas.review import AgentExecutionStatus, ReviewMode, ReviewResponse, ReviewSummary

logger = logging.getLogger(__name__)

REVIEWS_COLLECTION = "reviews"


class PersistenceError(Exception):
    """Raised when a MongoDB persistence operation fails."""


class ReviewRepository:
    """Repository wrapping a PyMongo database for review history persistence."""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._collection = db[REVIEWS_COLLECTION]

    def ensure_indexes(self) -> None:
        """Create indexes needed for chronological history pagination."""
        try:
            self._collection.create_index([("submitted_at", -1)])
        except Exception as exc:
            logger.debug("Could not ensure MongoDB index on submitted_at: %s", exc)

    def save(self, review: ReviewResponse, code_snippet: str) -> None:
        """Persist a completed review (single or multi-agent) without storing full source code."""
        doc = review.model_dump(mode="json")
        doc["_id"] = review.id
        # Store submitted_at as a UTC datetime for chronological sorting in MongoDB.
        doc["submitted_at"] = review.submitted_at
        doc["code_snippet"] = code_snippet[:500]
        doc["agent_statuses"] = {
            r.agent.value: r.status.value for r in review.agent_results
        }

        try:
            self.ensure_indexes()
            self._collection.replace_one({"_id": review.id}, doc, upsert=True)
        except Exception as exc:
            logger.warning("Failed to persist review %s to MongoDB: %s", review.id, exc)
            raise PersistenceError(f"Failed to save review: {exc}") from exc

    def get_by_id(self, review_id: str) -> ReviewResponse | None:
        """Retrieve a persisted review by its UUID string, supporting legacy single-review docs."""
        try:
            doc = self._collection.find_one({"_id": review_id})
        except Exception as exc:
            logger.error("Failed to retrieve review %s from MongoDB: %s", review_id, exc)
            raise PersistenceError(f"Failed to retrieve review: {exc}") from exc

        if not doc:
            return None

        payload = dict(doc)
        if "id" not in payload and "_id" in payload:
            payload["id"] = str(payload["_id"])
        payload.pop("_id", None)
        payload.pop("code_snippet", None)
        payload.pop("agent_statuses", None)
        return ReviewResponse.model_validate(payload)

    def list_paginated(self, page: int = 1, page_size: int = 20) -> PaginatedResponse[ReviewSummary]:
        """Return paginated ReviewSummary items sorted newest-first."""
        skip = (page - 1) * page_size
        projection = {
            "_id": 1,
            "id": 1,
            "submitted_at": 1,
            "code_snippet": 1,
            "finding_counts": 1,
            "language": 1,
            "review_mode": 1,
            "agent_statuses": 1,
        }

        try:
            total = int(self._collection.count_documents({}))
            cursor = (
                self._collection.find({}, projection)
                .sort("submitted_at", -1)
                .skip(skip)
                .limit(page_size)
            )
            docs = list(cursor)
        except Exception as exc:
            logger.error("Failed to list review history from MongoDB: %s", exc)
            raise PersistenceError(f"Failed to list review history: {exc}") from exc

        items: list[ReviewSummary] = []
        for doc in docs:
            review_id = str(doc.get("id") or doc.get("_id") or "")
            raw_mode = doc.get("review_mode", ReviewMode.single.value)
            try:
                review_mode = ReviewMode(raw_mode)
            except ValueError:
                review_mode = ReviewMode.single

            raw_statuses = doc.get("agent_statuses") or {}
            agent_statuses: dict[str, AgentExecutionStatus] = {}
            if isinstance(raw_statuses, dict):
                for k, v in raw_statuses.items():
                    try:
                        agent_statuses[str(k)] = AgentExecutionStatus(v)
                    except ValueError:
                        continue

            submitted_at = doc.get("submitted_at") or datetime.now(tz=UTC)
            counts_data = doc.get("finding_counts") or {}
            finding_counts = (
                counts_data
                if isinstance(counts_data, FindingCounts)
                else FindingCounts.model_validate(counts_data)
            )

            items.append(
                ReviewSummary(
                    id=review_id,
                    submitted_at=submitted_at,
                    code_snippet=str(doc.get("code_snippet") or ""),
                    finding_counts=finding_counts,
                    language=str(doc.get("language") or "python"),
                    review_mode=review_mode,
                    agent_statuses=agent_statuses,
                )
            )

        return PaginatedResponse[ReviewSummary](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        )
