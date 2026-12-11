import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { WorkspacePage } from '../pages/WorkspacePage';
import { HistoryPage } from '../pages/HistoryPage';
import { ReviewDetailPage } from '../pages/ReviewDetailPage';
import { apiClient, ApiError } from '../api/client';
import type { PaginatedResponse, ReviewResponse, ReviewSummary } from '../types/review';

vi.mock('../api/client', () => {
  return {
    apiClient: {
      submitReview: vi.fn(),
      getHistory: vi.fn(),
      getReview: vi.fn(),
    },
    ApiError: class extends Error {
      status: number;
      code: string;
      detail: string;
      constructor(status: number, code: string, detail: string) {
        super(detail);
        this.status = status;
        this.code = code;
        this.detail = detail;
      }
    },
  };
});

const baseMultiAgentResponse: ReviewResponse = {
  id: '9fa85f64-5717-4562-b3fc-2c963f66afa9',
  submitted_at: '2026-12-12T00:00:00Z',
  code_hash: 'b'.repeat(64),
  language: 'python',
  review_mode: 'multi_agent',
  summary: 'Multi-agent python review completed across 3/3 reviewers.',
  partial_failure: false,
  deduplicated_count: 0,
  static_analysis_ran: false,
  rag_context_retrieved: true,
  finding_counts: { critical: 1, high: 0, medium: 1, low: 1, info: 0 },
  findings: [
    {
      id: 'sec-1',
      source: 'llm',
      severity: 'critical',
      category: 'security',
      rule_id: null,
      title: 'OS Command Injection via os.system',
      explanation: 'Untrusted argument interpolated into shell command.',
      evidence: 'os.system(cmd)',
      line_range: { start: 3, end: 3 },
      patch: { original: 'os.system(cmd)', suggested: 'subprocess.run(["echo", arg], check=True)' },
      citations: [],
      verification_status: 'unverified',
      agent: 'security',
      contributing_agents: ['security'],
    },
    {
      id: 'bug-1',
      source: 'llm',
      severity: 'medium',
      category: 'correctness',
      rule_id: null,
      title: 'Unhandled None input on arg',
      explanation: 'Function crashes if arg is None.',
      evidence: 'arg.strip()',
      line_range: { start: 2, end: 2 },
      patch: null,
      citations: [],
      verification_status: 'unverified',
      agent: 'bug_detection',
      contributing_agents: ['bug_detection'],
    },
    {
      id: 'qual-1',
      source: 'llm',
      severity: 'low',
      category: 'maintainability',
      rule_id: null,
      title: 'Unclear function name fn',
      explanation: 'Rename fn to describe its domain operation.',
      evidence: 'def fn(arg):',
      line_range: { start: 1, end: 1 },
      patch: null,
      citations: [],
      verification_status: 'unverified',
      agent: 'code_quality',
      contributing_agents: ['code_quality'],
    },
  ],
  agent_results: [
    {
      agent: 'security',
      agent_name: 'Security Reviewer',
      description: 'Identifies injection, secrets, and unsafe APIs.',
      status: 'completed',
      summary: 'Found critical command injection.',
      findings: [
        {
          id: 'sec-1',
          source: 'llm',
          severity: 'critical',
          category: 'security',
          rule_id: null,
          title: 'OS Command Injection via os.system',
          explanation: 'Untrusted argument interpolated into shell command.',
          evidence: 'os.system(cmd)',
          line_range: { start: 3, end: 3 },
          patch: { original: 'os.system(cmd)', suggested: 'subprocess.run(["echo", arg], check=True)' },
          citations: [],
          verification_status: 'unverified',
          agent: 'security',
          contributing_agents: ['security'],
        },
      ],
      finding_count: 1,
      rag_context_retrieved: true,
    },
    {
      agent: 'bug_detection',
      agent_name: 'Bug Detection Reviewer',
      description: 'Detects logic, null-handling, and edge-case bugs.',
      status: 'completed',
      summary: 'Found None dereference risk.',
      findings: [
        {
          id: 'bug-1',
          source: 'llm',
          severity: 'medium',
          category: 'correctness',
          rule_id: null,
          title: 'Unhandled None input on arg',
          explanation: 'Function crashes if arg is None.',
          evidence: 'arg.strip()',
          line_range: { start: 2, end: 2 },
          patch: null,
          citations: [],
          verification_status: 'unverified',
          agent: 'bug_detection',
          contributing_agents: ['bug_detection'],
        },
      ],
      finding_count: 1,
      rag_context_retrieved: true,
    },
    {
      agent: 'code_quality',
      agent_name: 'Code Quality Reviewer',
      description: 'Evaluates naming, complexity, and maintainability.',
      status: 'completed',
      summary: 'Suggested clearer function naming.',
      findings: [
        {
          id: 'qual-1',
          source: 'llm',
          severity: 'low',
          category: 'maintainability',
          rule_id: null,
          title: 'Unclear function name fn',
          explanation: 'Rename fn to describe its domain operation.',
          evidence: 'def fn(arg):',
          line_range: { start: 1, end: 1 },
          patch: null,
          citations: [],
          verification_status: 'unverified',
          agent: 'code_quality',
          contributing_agents: ['code_quality'],
        },
      ],
      finding_count: 1,
      rag_context_retrieved: true,
    },
  ],
};

describe('Multi-Agent Workspace & History Flows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('allows selecting Multi-Agent Review mode and submits review_mode="multi_agent"', async () => {
    const spy = vi.spyOn(apiClient, 'submitReview').mockResolvedValueOnce(baseMultiAgentResponse);

    render(<WorkspacePage />);

    const singleBtn = screen.getByRole('radio', { name: /Single Reviewer/i });
    const multiBtn = screen.getByRole('radio', { name: /Multi-Agent Review/i });
    expect(singleBtn).toHaveAttribute('aria-checked', 'true');
    expect(multiBtn).toHaveAttribute('aria-checked', 'false');

    fireEvent.click(multiBtn);
    expect(multiBtn).toHaveAttribute('aria-checked', 'true');

    const textarea = screen.getByLabelText('Python code input');
    fireEvent.change(textarea, { target: { value: 'def fn(arg):\n    os.system(arg)\n' } });

    fireEvent.click(screen.getByRole('button', { name: /Run Code Review/i }));

    expect(spy).toHaveBeenCalledWith({
      code: 'def fn(arg):\n    os.system(arg)\n',
      language: 'python',
      context: null,
      review_mode: 'multi_agent',
    });

    // Individual agent sections rendered
    expect(await screen.findByTestId('agent-section-security')).toBeInTheDocument();
    expect(screen.getByTestId('agent-section-bug_detection')).toBeInTheDocument();
    expect(screen.getByTestId('agent-section-code_quality')).toBeInTheDocument();

    expect(screen.getByText('OS Command Injection via os.system')).toBeInTheDocument();
    expect(screen.getByText('Unhandled None input on arg')).toBeInTheDocument();
    expect(screen.getByText('Unclear function name fn')).toBeInTheDocument();
    expect(screen.getAllByText('Completed')).toHaveLength(3);

    // Switch to Combined Findings tab and verify agent attribution badges
    fireEvent.click(screen.getByRole('tab', { name: /Combined Findings/i }));
    expect(await screen.findByTestId('combined-findings-list')).toBeInTheDocument();
    expect(screen.getByText('OS Command Injection via os.system')).toBeInTheDocument();
    expect(screen.getByText('Security Reviewer')).toBeInTheDocument();
    expect(screen.getByText('Bug Detection Reviewer')).toBeInTheDocument();
    expect(screen.getByText('Code Quality Reviewer')).toBeInTheDocument();
  });

  it('shows three running agent cards while multi-agent request is in progress', async () => {
    let resolveFn!: (value: ReviewResponse) => void;
    const pendingPromise = new Promise<ReviewResponse>((resolve) => {
      resolveFn = resolve;
    });
    vi.spyOn(apiClient, 'submitReview').mockReturnValueOnce(pendingPromise);

    render(<WorkspacePage />);
    fireEvent.click(screen.getByRole('radio', { name: /Multi-Agent Review/i }));
    fireEvent.change(screen.getByLabelText('Python code input'), {
      target: { value: 'x = 1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Code Review/i }));

    expect(await screen.findByTestId('multi-agent-loading-cards')).toBeInTheDocument();
    expect(screen.getAllByText('Running')).toHaveLength(3);

    resolveFn(baseMultiAgentResponse);
    expect(await screen.findByTestId('multi-agent-results')).toBeInTheDocument();
  });

  it('renders partial success clearly when one agent fails', async () => {
    const partialResponse: ReviewResponse = {
      ...baseMultiAgentResponse,
      partial_failure: true,
      findings: [baseMultiAgentResponse.findings[0], baseMultiAgentResponse.findings[2]],
      finding_counts: { critical: 1, high: 0, medium: 0, low: 1, info: 0 },
      agent_results: [
        baseMultiAgentResponse.agent_results![0],
        {
          agent: 'bug_detection',
          agent_name: 'Bug Detection Reviewer',
          description: 'Detects logic, null-handling, and edge-case bugs.',
          status: 'timed_out',
          summary: '',
          findings: [],
          finding_count: 0,
          rag_context_retrieved: true,
          error_message: 'Bug Detection Reviewer timed out before completing analysis.',
          error_code: 'LLM_TIMEOUT',
        },
        baseMultiAgentResponse.agent_results![2],
      ],
    };

    vi.spyOn(apiClient, 'submitReview').mockResolvedValueOnce(partialResponse);

    render(<WorkspacePage />);
    fireEvent.click(screen.getByRole('radio', { name: /Multi-Agent Review/i }));
    fireEvent.change(screen.getByLabelText('Python code input'), {
      target: { value: 'def f(): pass' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Code Review/i }));

    expect(await screen.findByText(/Partial Multi-Agent Review Completed/i)).toBeInTheDocument();
    expect(screen.getByText('Timed Out')).toBeInTheDocument();
    expect(screen.getByText('Bug Detection Reviewer Timed Out')).toBeInTheDocument();
    expect(screen.getByText('OS Command Injection via os.system')).toBeInTheDocument();
    expect(screen.getByText('Unclear function name fn')).toBeInTheDocument();
  });

  it('handles complete failure (503) in multi-agent mode', async () => {
    vi.spyOn(apiClient, 'submitReview').mockRejectedValueOnce(
      new ApiError(
        503,
        'SERVICE_UNAVAILABLE',
        'All three reviewer agents failed to complete analysis. Please retry later.'
      )
    );

    render(<WorkspacePage />);
    fireEvent.click(screen.getByRole('radio', { name: /Multi-Agent Review/i }));
    fireEvent.change(screen.getByLabelText('Python code input'), {
      target: { value: 'def f(): pass' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Code Review/i }));

    expect(await screen.findByText(/Service Temporarily Unavailable/i)).toBeInTheDocument();
    expect(
      screen.getByText(/All three reviewer agents failed to complete analysis/i)
    ).toBeInTheDocument();
  });

  it('renders multi-agent history badge and detail page from persisted review', async () => {
    const historyResp: PaginatedResponse<ReviewSummary> = {
      items: [
        {
          id: baseMultiAgentResponse.id,
          submitted_at: '2026-12-12T00:00:00Z',
          code_snippet: 'def fn(arg):\n    os.system(arg)',
          finding_counts: { critical: 1, high: 0, medium: 1, low: 1, info: 0 },
          language: 'python',
          review_mode: 'multi_agent',
          agent_statuses: {
            security: 'completed',
            bug_detection: 'completed',
            code_quality: 'completed',
          },
        },
      ],
      total: 1,
      page: 1,
      page_size: 10,
      total_pages: 1,
    };

    vi.spyOn(apiClient, 'getHistory').mockResolvedValueOnce(historyResp);
    vi.spyOn(apiClient, 'getReview').mockResolvedValueOnce(baseMultiAgentResponse);

    render(
      <MemoryRouter initialEntries={['/history']}>
        <Routes>
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/reviews/:reviewId" element={<ReviewDetailPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText('Multi-Agent')).toBeInTheDocument();
    const detailLink = screen.getByRole('link', { name: /View Details/i });
    fireEvent.click(detailLink);

    await waitFor(() => {
      expect(screen.getByTestId('multi-agent-results')).toBeInTheDocument();
    });
    expect(screen.getByText('OS Command Injection via os.system')).toBeInTheDocument();
  });
});
