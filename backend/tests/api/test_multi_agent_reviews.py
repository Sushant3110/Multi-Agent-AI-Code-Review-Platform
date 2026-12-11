"""API and persistence integration tests for multi-agent reviews and history."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from app.schemas.finding import AgentRole
from app.schemas.review import AgentExecutionStatus, ReviewMode

SAMPLE_CODE = (
    "import os\n"
    "def backup(folder):\n"
    "    if folder == None:\n"
    "        return 0\n"
    "    os.system(f'tar -czf out.tar.gz {folder}')\n"
)


def _mock_model_factory(
    *,
    fail_roles: set[str] | None = None,
    quota_all: bool = False,
):
    fail_roles = fail_roles or set()
    call_log: list[str] = []

    def _ctor(*, model_name, system_instruction, generation_config):
        model = MagicMock()

        def _generate(prompt, request_options=None):
            if quota_all:
                from google.api_core.exceptions import ResourceExhausted

                raise ResourceExhausted("429 quota exceeded")

            if "Security Reviewer" in system_instruction:
                call_log.append("security")
                if "security" in fail_roles:
                    raise RuntimeError("Security agent failure")
                return MagicMock(
                    text=json.dumps(
                        {
                            "summary": "Detected command injection via os.system.",
                            "findings": [
                                {
                                    "title": "Command injection in backup",
                                    "severity": "critical",
                                    "category": "security",
                                    "explanation": "Unsanitized folder interpolated into os.system.",
                                    "evidence": "os.system(f'tar -czf out.tar.gz {folder}')",
                                    "line_range": {"start": 5, "end": 5},
                                    "patch": {
                                        "original": "os.system(f'tar -czf out.tar.gz {folder}')",
                                        "suggested": "subprocess.run(['tar', '-czf', 'out.tar.gz', folder], check=True)",
                                    },
                                }
                            ],
                        }
                    )
                )

            if "Bug Detection Reviewer" in system_instruction:
                call_log.append("bug_detection")
                if "bug_detection" in fail_roles:
                    from google.api_core.exceptions import DeadlineExceeded

                    raise DeadlineExceeded("Bug agent timed out")
                return MagicMock(
                    text=json.dumps(
                        {
                            "summary": "Potential missing type check when folder is empty string.",
                            "findings": [
                                {
                                    "title": "Empty folder string not rejected",
                                    "severity": "medium",
                                    "category": "correctness",
                                    "explanation": "Empty string passes None check and archives working directory.",
                                    "evidence": "if folder == None:",
                                    "line_range": {"start": 3, "end": 4},
                                }
                            ],
                        }
                    )
                )

            call_log.append("code_quality")
            if "code_quality" in fail_roles:
                raise ValueError("Quality agent failure")
            return MagicMock(
                text=json.dumps(
                    {
                        "summary": "Identity comparison should use 'is None'.",
                        "findings": [
                            {
                                "title": "Use 'is None' instead of '== None'",
                                "severity": "low",
                                "category": "style",
                                "explanation": "PEP 8 requires identity comparison with None.",
                                "evidence": "if folder == None:",
                                "line_range": {"start": 3, "end": 3},
                            }
                        ],
                    }
                )
            )

        model.generate_content.side_effect = _generate
        return model

    return _ctor, call_log


class TestMultiAgentReviewAPI:
    """End-to-end API tests for multi_agent and single review modes + persistence."""

    def test_multi_agent_review_makes_three_calls_and_persists_history(self, client, test_app):
        test_app.state.settings.gemini_api_key = "valid-test-key"
        test_app.state.settings.gemini_max_retries = 0
        factory, call_log = _mock_model_factory()

        with patch("google.generativeai.GenerativeModel", side_effect=factory):
            resp = client.post(
                "/api/v1/reviews",
                json={
                    "code": SAMPLE_CODE,
                    "language": "python",
                    "context": "CLI backup helper",
                    "review_mode": "multi_agent",
                },
            )

        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["review_mode"] == "multi_agent"
        assert data["partial_failure"] is False
        assert sorted(call_log) == ["bug_detection", "code_quality", "security"]

        # Verify individual agent results
        assert len(data["agent_results"]) == 3
        agents_by_role = {a["agent"]: a for a in data["agent_results"]}
        assert agents_by_role["security"]["status"] == "completed"
        assert agents_by_role["security"]["finding_count"] == 1
        assert agents_by_role["bug_detection"]["status"] == "completed"
        assert agents_by_role["bug_detection"]["finding_count"] == 1
        assert agents_by_role["code_quality"]["status"] == "completed"
        assert agents_by_role["code_quality"]["finding_count"] == 1

        # Verify combined findings preserve attribution and severity ordering
        assert len(data["findings"]) == 3
        assert data["findings"][0]["severity"] == "critical"
        assert data["findings"][0]["agent"] == "security"
        assert data["findings"][1]["agent"] == "bug_detection"
        assert data["findings"][2]["agent"] == "code_quality"

        # Verify persisted review can be retrieved by ID and appears in history
        review_id = data["id"]
        detail_resp = client.get(f"/api/v1/reviews/{review_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["id"] == review_id
        assert detail["review_mode"] == "multi_agent"
        assert len(detail["agent_results"]) == 3

        history_resp = client.get("/api/v1/history")
        assert history_resp.status_code == 200
        hist = history_resp.json()
        assert hist["total"] == 1
        assert hist["items"][0]["id"] == review_id
        assert hist["items"][0]["review_mode"] == "multi_agent"
        assert hist["items"][0]["agent_statuses"]["security"] == "completed"

    def test_partial_failure_returns_200_with_completed_agents_and_failed_status(self, client, test_app):
        test_app.state.settings.gemini_api_key = "valid-test-key"
        test_app.state.settings.gemini_max_retries = 0
        factory, _ = _mock_model_factory(fail_roles={"bug_detection"})

        with patch("google.generativeai.GenerativeModel", side_effect=factory):
            resp = client.post(
                "/api/v1/reviews",
                json={
                    "code": SAMPLE_CODE,
                    "language": "python",
                    "review_mode": "multi_agent",
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["partial_failure"] is True
        assert len(data["findings"]) == 2
        agents_by_role = {a["agent"]: a for a in data["agent_results"]}
        assert agents_by_role["security"]["status"] == "completed"
        assert agents_by_role["code_quality"]["status"] == "completed"
        assert agents_by_role["bug_detection"]["status"] == "timed_out"
        assert agents_by_role["bug_detection"]["finding_count"] == 0
        assert agents_by_role["bug_detection"]["error_message"]

    def test_all_agents_failing_returns_503_error_envelope(self, client, test_app):
        test_app.state.settings.gemini_api_key = "valid-test-key"
        test_app.state.settings.gemini_max_retries = 0
        factory, _ = _mock_model_factory(quota_all=True)

        with patch("google.generativeai.GenerativeModel", side_effect=factory):
            resp = client.post(
                "/api/v1/reviews",
                json={
                    "code": SAMPLE_CODE,
                    "language": "python",
                    "review_mode": "multi_agent",
                },
            )

        assert resp.status_code == 503
        err = resp.json()
        assert err["code"] == "SERVICE_UNAVAILABLE"
        assert "quota" in err["detail"].lower()

    def test_invalid_review_mode_returns_422(self, client):
        resp = client.post(
            "/api/v1/reviews",
            json={
                "code": SAMPLE_CODE,
                "language": "python",
                "review_mode": "ten_agents",
            },
        )
        assert resp.status_code == 422
        assert resp.json()["code"] == "VALIDATION_ERROR"

    def test_legacy_single_review_history_record_compatibility(self, client, test_app):
        """Legacy single-review documents missing multi-agent fields must still load cleanly."""
        legacy_id = "11111111-2222-3333-4444-555555555555"
        test_app.state.mongo_db["reviews"].replace_one(
            {"_id": legacy_id},
            {
                "_id": legacy_id,
                "id": legacy_id,
                "submitted_at": datetime.now(tz=UTC),
                "code_hash": "a" * 64,
                "code_snippet": "print('legacy')",
                "language": "python",
                "summary": "Legacy single review.",
                "findings": [],
                "static_analysis_ran": False,
                "rag_context_retrieved": False,
                "finding_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0},
            },
            upsert=True,
        )

        # Also create a new single-mode review via API
        mock_resp = MagicMock(text=json.dumps({"summary": "Single OK.", "findings": []}))
        with patch("google.generativeai.GenerativeModel") as mock_cls:
            mock_model = MagicMock()
            mock_model.generate_content.return_value = mock_resp
            mock_cls.return_value = mock_model

            single_resp = client.post(
                "/api/v1/reviews",
                json={"code": "x = 1\n", "language": "python"},
            )
        assert single_resp.status_code == 200
        assert single_resp.json()["review_mode"] == ReviewMode.single.value

        detail_resp = client.get(f"/api/v1/reviews/{legacy_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["review_mode"] == "single"
        assert detail_resp.json()["agent_results"] == []

        history_resp = client.get("/api/v1/history")
        assert history_resp.status_code == 200
        hist = history_resp.json()
        assert hist["total"] == 2
        assert all(item["review_mode"] == "single" for item in hist["items"])

    def test_history_returns_503_when_mongo_unavailable(self, client, test_app):
        test_app.state.mongo_db = None
        resp = client.get("/api/v1/history")
        assert resp.status_code == 503
        assert resp.json()["code"] == "SERVICE_UNAVAILABLE"

    def test_capabilities_lists_supported_review_modes(self, client):
        resp = client.get("/api/v1/capabilities")
        assert resp.status_code == 200
        data = resp.json()
        assert "single" in data["supported_review_modes"]
        assert "multi_agent" in data["supported_review_modes"]
        # Ensure enums are aligned
        assert AgentRole.security.value == "security"
        assert AgentExecutionStatus.timed_out.value == "timed_out"
