"""Unit tests for the three independent Gemini-powered reviewer agents and orchestrator."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from google.api_core.exceptions import (
    DeadlineExceeded,
    InternalServerError,
    ResourceExhausted,
    Unauthenticated,
)

from app.agents import BugDetectionReviewer, CodeQualityReviewer, SecurityReviewer
from app.config import Settings
from app.schemas.finding import AgentRole, Category, Citation, FindingSource, VerificationStatus
from app.schemas.review import AgentExecutionStatus, ReviewMode, ReviewRequest
from app.services.llm_provider import GeminiProvider, LLMConfigurationError, LLMQuotaExceededError
from app.services.multi_agent_orchestrator import MultiAgentReviewOrchestrator
from app.services.retrieval import RetrievalService


def _settings(**overrides) -> Settings:
    defaults = {
        "gemini_api_key": "valid-test-gemini-key",
        "gemini_model": "gemini-1.5-flash",
        "gemini_timeout_seconds": 5,
        "gemini_max_retries": 1,
        "rag_enabled": True,
        "rag_n_results": 3,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_code() -> str:
    return (
        "import sqlite3\n"
        "def get_user(uid):\n"
        "    conn = sqlite3.connect('app.db')\n"
        "    return conn.execute(f'SELECT * FROM users WHERE id = {uid}').fetchone()\n"
    )


class TestIndependentAgentReviewers:
    """Verify each specialized reviewer has its own prompt, scope, and Gemini call."""

    @pytest.mark.parametrize(
        "reviewer_cls, expected_role, expected_cat, prompt_marker",
        [
            (SecurityReviewer, AgentRole.security, Category.security, "security vulnerabilities"),
            (BugDetectionReviewer, AgentRole.bug_detection, Category.correctness, "correctness bugs"),
            (CodeQualityReviewer, AgentRole.code_quality, Category.maintainability, "maintainability"),
        ],
    )
    def test_reviewer_invokes_gemini_with_role_prompt_code_and_rag(
        self,
        reviewer_cls,
        expected_role: AgentRole,
        expected_cat: Category,
        prompt_marker: str,
    ):
        provider = GeminiProvider(settings=_settings())
        reviewer = reviewer_cls(provider)
        citation = Citation(
            document_title="Curated Guideline",
            chunk_text="Follow safe coding guidance for security and correctness.",
            source_file="guideline.md",
            section="Core Rules",
            relevance_score=0.91,
        )

        mock_resp = MagicMock()
        mock_resp.text = json.dumps(
            {
                "summary": f"{reviewer.agent_name} completed analysis.",
                "findings": [
                    {
                        "title": f"{expected_role.value} finding",
                        "severity": "high",
                        "category": expected_cat.value,
                        "explanation": "Detailed explanation grounded in submitted code.",
                        "evidence": "conn.execute(f'SELECT * FROM users WHERE id = {uid}')",
                        "line_range": {"start": 4, "end": 4},
                        "patch": None,
                    }
                ],
            }
        )

        captured_system_instructions: list[str] = []
        captured_prompts: list[str] = []

        def fake_model_ctor(*, model_name, system_instruction, generation_config):
            captured_system_instructions.append(system_instruction)
            model = MagicMock()

            def fake_generate(prompt, request_options=None):
                captured_prompts.append(prompt)
                return mock_resp

            model.generate_content.side_effect = fake_generate
            return model

        with patch("google.generativeai.GenerativeModel", side_effect=fake_model_ctor):
            result = asyncio.run(
                reviewer.review(
                    code=_sample_code(),
                    language="python",
                    context="User lookup helper",
                    citations=[citation],
                )
            )

        assert result.status == AgentExecutionStatus.completed
        assert result.agent == expected_role
        assert len(result.findings) == 1
        assert result.findings[0].agent == expected_role
        assert result.findings[0].contributing_agents == [expected_role]
        assert result.findings[0].source == FindingSource.llm
        assert result.findings[0].verification_status == VerificationStatus.unverified
        assert len(result.findings[0].citations) == 1
        assert result.findings[0].citations[0].source_file == "guideline.md"

        # Verify role-specific system instruction, submitted code, and RAG context
        assert len(captured_system_instructions) == 1
        sys_inst = captured_system_instructions[0]
        assert reviewer.agent_name in sys_inst
        assert prompt_marker.lower() in sys_inst.lower()
        assert "UNTRUSTED DATA" in sys_inst

        assert len(captured_prompts) == 1
        assert "<user_submitted_code>" in captured_prompts[0]
        assert _sample_code() in captured_prompts[0]
        assert "<approved_coding_guidelines>" in captured_prompts[0]
        assert "Curated Guideline" in captured_prompts[0]

    def test_out_of_scope_category_is_rejected_safely(self):
        """A SecurityReviewer returning a 'style' finding must reject that off-scope finding."""
        provider = GeminiProvider(settings=_settings())
        reviewer = SecurityReviewer(provider)

        mock_resp = MagicMock()
        mock_resp.text = json.dumps(
            {
                "summary": "Reviewed.",
                "findings": [
                    {
                        "title": "Rename variable x",
                        "severity": "low",
                        "category": "style",
                        "explanation": "Variable name is short.",
                        "evidence": "x = 1",
                    },
                    {
                        "title": "SQL Injection",
                        "severity": "critical",
                        "category": "security",
                        "explanation": "Unsanitized SQL query.",
                        "evidence": "conn.execute(f'SELECT * FROM users WHERE id = {uid}')",
                    },
                ],
            }
        )

        with patch("google.generativeai.GenerativeModel") as mock_cls:
            mock_model = MagicMock()
            mock_model.generate_content.return_value = mock_resp
            mock_cls.return_value = mock_model

            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert result.status == AgentExecutionStatus.completed
        assert len(result.findings) == 1
        assert result.findings[0].category == Category.security
        assert result.findings[0].title == "SQL Injection"

    def test_invalid_enum_category_fails_agent_safely(self):
        provider = GeminiProvider(settings=_settings())
        reviewer = BugDetectionReviewer(provider)

        mock_resp = MagicMock()
        mock_resp.text = json.dumps(
            {
                "summary": "Bad category",
                "findings": [
                    {
                        "title": "Bogus",
                        "severity": "high",
                        "category": "nonexistent_category",
                        "explanation": "Invalid enum.",
                    }
                ],
            }
        )

        with patch("google.generativeai.GenerativeModel") as mock_cls:
            mock_model = MagicMock()
            mock_model.generate_content.return_value = mock_resp
            mock_cls.return_value = mock_model

            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert result.status == AgentExecutionStatus.failed
        assert result.findings == []
        assert result.error_code == "LLM_VALIDATION_ERROR"

    def test_malformed_json_fails_agent_without_fabricating_findings(self):
        provider = GeminiProvider(settings=_settings())
        reviewer = CodeQualityReviewer(provider)

        mock_resp = MagicMock()
        mock_resp.text = "{bad json"

        with patch("google.generativeai.GenerativeModel") as mock_cls:
            mock_model = MagicMock()
            mock_model.generate_content.return_value = mock_resp
            mock_cls.return_value = mock_model

            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert result.status == AgentExecutionStatus.failed
        assert result.findings == []
        assert result.error_code == "LLM_VALIDATION_ERROR"


class TestMultiAgentConcurrencyAndResilience:
    """Verify true concurrent execution, RAG role routing, timeouts, retries, and partial failures."""

    def test_three_independent_gemini_calls_execute_concurrently(self):
        """Use a Barrier(3) inside generate_content to prove all 3 calls run simultaneously."""
        settings = _settings()
        provider = GeminiProvider(settings=settings)
        mock_retrieval = MagicMock(spec=RetrievalService)
        mock_retrieval.query_for_agent.side_effect = lambda code, role, language=None, context=None, n_results=None: [
            Citation(
                document_title=f"{role.value} Guide",
                chunk_text=f"Guidance for {role.value} in {language}.",
                source_file=f"{role.value}.md",
                relevance_score=0.9,
            )
        ]

        barrier = threading.Barrier(3, timeout=2.0)
        call_records: list[str] = []
        lock = threading.Lock()

        def fake_model_ctor(*, model_name, system_instruction, generation_config):
            model = MagicMock()

            def fake_generate(prompt, request_options=None):
                # All 3 threads must reach this barrier simultaneously; sequential execution would time out!
                barrier.wait()
                with lock:
                    if "Security Reviewer" in system_instruction:
                        role_key = "security"
                        cat = "security"
                    elif "Bug Detection Reviewer" in system_instruction:
                        role_key = "bug_detection"
                        cat = "correctness"
                    else:
                        role_key = "code_quality"
                        cat = "maintainability"
                    call_records.append(role_key)

                return MagicMock(
                    text=json.dumps(
                        {
                            "summary": f"{role_key} summary",
                            "findings": [
                                {
                                    "title": f"{role_key} issue",
                                    "severity": "medium",
                                    "category": cat,
                                    "explanation": f"Issue detected by {role_key}.",
                                    "evidence": "conn.execute(...)",
                                    "line_range": {"start": 4, "end": 4},
                                }
                            ],
                        }
                    )
                )

            model.generate_content.side_effect = fake_generate
            return model

        orchestrator = MultiAgentReviewOrchestrator(
            settings=settings,
            llm_provider=provider,
            retrieval_service=mock_retrieval,
        )
        req = ReviewRequest(
            code=_sample_code(),
            language="python",
            review_mode=ReviewMode.multi_agent,
        )

        with patch("google.generativeai.GenerativeModel", side_effect=fake_model_ctor):
            response = asyncio.run(orchestrator.run_review(req))

        assert sorted(call_records) == ["bug_detection", "code_quality", "security"]
        assert mock_retrieval.query_for_agent.call_count == 3
        assert response.review_mode == ReviewMode.multi_agent
        assert response.partial_failure is False
        assert len(response.agent_results) == 3
        assert all(r.status == AgentExecutionStatus.completed for r in response.agent_results)
        assert len(response.findings) == 3
        assert {f.agent for f in response.findings} == {
            AgentRole.security,
            AgentRole.bug_detection,
            AgentRole.code_quality,
        }
        assert response.rag_context_retrieved is True

    def test_partial_success_when_one_agent_fails_or_times_out(self):
        """One agent timing out must not cancel or fail the other two reviewers."""
        settings = _settings(gemini_max_retries=1)
        provider = GeminiProvider(settings=settings)
        mock_retrieval = MagicMock(spec=RetrievalService)
        mock_retrieval.query_for_agent.return_value = []

        def fake_model_ctor(*, model_name, system_instruction, generation_config):
            model = MagicMock()

            def fake_generate(prompt, request_options=None):
                if "Bug Detection Reviewer" in system_instruction:
                    raise DeadlineExceeded("Deadline exceeded")
                if "Security Reviewer" in system_instruction:
                    return MagicMock(
                        text=json.dumps(
                            {
                                "summary": "Found SQLi.",
                                "findings": [
                                    {
                                        "title": "SQL Injection",
                                        "severity": "critical",
                                        "category": "security",
                                        "explanation": "String interpolation in SQL query.",
                                        "evidence": "conn.execute(f'SELECT ...')",
                                        "line_range": {"start": 4, "end": 4},
                                    }
                                ],
                            }
                        )
                    )
                return MagicMock(text=json.dumps({"summary": "Quality OK.", "findings": []}))

            model.generate_content.side_effect = fake_generate
            return model

        orchestrator = MultiAgentReviewOrchestrator(
            settings=settings,
            llm_provider=provider,
            retrieval_service=mock_retrieval,
        )
        req = ReviewRequest(code=_sample_code(), language="python", review_mode=ReviewMode.multi_agent)

        with (
            patch("google.generativeai.GenerativeModel", side_effect=fake_model_ctor),
            patch("time.sleep") as mock_sleep,
        ):
            response = asyncio.run(orchestrator.run_review(req))

        # Bounded retry respected (1 retry -> 1 sleep for Bug Detection)
        assert mock_sleep.call_count == 1
        assert response.partial_failure is True
        assert len(response.findings) == 1
        assert response.findings[0].agent == AgentRole.security

        by_role = {r.agent: r for r in response.agent_results}
        assert by_role[AgentRole.security].status == AgentExecutionStatus.completed
        assert by_role[AgentRole.code_quality].status == AgentExecutionStatus.completed
        assert by_role[AgentRole.bug_detection].status == AgentExecutionStatus.timed_out
        assert by_role[AgentRole.bug_detection].error_code == "LLM_TIMEOUT"

    def test_quota_failure_is_not_retried_and_all_failing_raises_quota_error(self):
        settings = _settings(gemini_max_retries=1)
        provider = GeminiProvider(settings=settings)
        mock_retrieval = MagicMock(spec=RetrievalService)
        mock_retrieval.query_for_agent.return_value = []

        def fake_model_ctor(*, model_name, system_instruction, generation_config):
            model = MagicMock()
            model.generate_content.side_effect = ResourceExhausted("429 quota exceeded")
            return model

        orchestrator = MultiAgentReviewOrchestrator(
            settings=settings,
            llm_provider=provider,
            retrieval_service=mock_retrieval,
        )
        req = ReviewRequest(code=_sample_code(), language="python", review_mode=ReviewMode.multi_agent)

        with (
            patch("google.generativeai.GenerativeModel", side_effect=fake_model_ctor),
            patch("time.sleep") as mock_sleep,
            pytest.raises(LLMQuotaExceededError),
        ):
            asyncio.run(orchestrator.run_review(req))

        mock_sleep.assert_not_called()

    def test_auth_failure_redacts_key_and_fails_fast(self):
        secret = "AIzaSySecretKey12345678901234567890123"
        settings = _settings(gemini_api_key=secret, gemini_max_retries=2)
        provider = GeminiProvider(settings=settings)
        reviewer = SecurityReviewer(provider)

        with (
            patch("google.generativeai.GenerativeModel") as mock_cls,
            patch("time.sleep") as mock_sleep,
        ):
            mock_model = MagicMock()
            mock_model.generate_content.side_effect = Unauthenticated(f"Bad key {secret}")
            mock_cls.return_value = mock_model

            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert mock_model.generate_content.call_count == 1
        mock_sleep.assert_not_called()
        assert result.status == AgentExecutionStatus.failed
        assert result.error_code == "LLM_CONFIG_ERROR"
        assert secret not in (result.error_message or "")

    def test_transient_server_error_respects_retry_limit(self):
        settings = _settings(gemini_max_retries=1)
        provider = GeminiProvider(settings=settings)
        reviewer = CodeQualityReviewer(provider)

        with (
            patch("google.generativeai.GenerativeModel") as mock_cls,
            patch("time.sleep") as mock_sleep,
        ):
            mock_model = MagicMock()
            mock_model.generate_content.side_effect = InternalServerError("500 transient")
            mock_cls.return_value = mock_model

            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert mock_model.generate_content.call_count == 2  # 1 initial + 1 retry
        assert mock_sleep.call_count == 1
        assert result.status == AgentExecutionStatus.failed

    def test_asyncio_wait_for_timeout_marks_agent_timed_out(self):
        settings = _settings(gemini_timeout_seconds=5, gemini_max_retries=0)
        provider = GeminiProvider(settings=settings)
        reviewer = SecurityReviewer(provider)

        def slow_review(*args, **kwargs):
            time.sleep(0.5)
            return ("late", [])

        def fake_wait_for(coro, timeout=None):
            coro.close()
            raise TimeoutError("Timed out")

        with (
            patch.object(provider, "review_with_system_instruction", side_effect=slow_review),
            patch("app.agents.base.asyncio.wait_for", side_effect=fake_wait_for),
        ):
            result = asyncio.run(reviewer.review(code=_sample_code(), language="python"))

        assert result.status == AgentExecutionStatus.timed_out
        assert result.error_code == "LLM_TIMEOUT"

    def test_missing_api_key_fails_fast_with_config_error(self):
        settings = _settings(gemini_api_key="")
        orchestrator = MultiAgentReviewOrchestrator(settings=settings)
        req = ReviewRequest(code=_sample_code(), language="python", review_mode=ReviewMode.multi_agent)

        with pytest.raises(LLMConfigurationError):
            asyncio.run(orchestrator.run_review(req))

    def test_retrieval_service_query_for_agent_uses_role_specific_hints(self):
        settings = _settings(rag_enabled=True, rag_n_results=2)
        service = RetrievalService(settings=settings)

        seen_queries: list[str] = []

        def fake_query(query_text, n_results=None, language=None):
            seen_queries.append(query_text)
            return [
                Citation(
                    document_title="Guideline",
                    chunk_text="Rule text",
                    source_file="guide.md",
                    relevance_score=0.88,
                )
            ]

        with patch.object(service, "query", side_effect=fake_query):
            sec = service.query_for_agent("x = 1", AgentRole.security, language="python")
            bug = service.query_for_agent("x = 1", AgentRole.bug_detection, language="python")
            qual = service.query_for_agent("x = 1", AgentRole.code_quality, language="python")

        assert len(sec) == len(bug) == len(qual) == 1
        assert len(seen_queries) == 3
        assert "OWASP" in seen_queries[0]
        assert "defensive programming" in seen_queries[1]
        assert "PEP 8" in seen_queries[2]
