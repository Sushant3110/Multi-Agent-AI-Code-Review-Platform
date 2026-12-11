/**
 * CodeSage AI — TypeScript Data Contracts
 * Mirroring backend Pydantic models in app/schemas/
 */

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export type Category =
  | 'security'
  | 'correctness'
  | 'performance'
  | 'maintainability'
  | 'style'
  | 'documentation';

export type FindingSource = 'llm' | 'ruff' | 'bandit';

export type VerificationStatus = 'deterministic' | 'unverified';

export type ReviewMode = 'single' | 'multi_agent';

export type AgentRole = 'security' | 'bug_detection' | 'code_quality';

export type AgentExecutionStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'failed'
  | 'timed_out';

export interface LineRange {
  start: number;
  end: number;
}

export interface Patch {
  original: string;
  suggested: string;
}

export interface Citation {
  document_title: string;
  chunk_text: string;
  source_file: string;
  relevance_score: number;
  source_url?: string | null;
  section?: string | null;
}

export interface Finding {
  id: string;
  source: FindingSource;
  severity: Severity;
  category: Category;
  rule_id: string | null;
  title: string;
  explanation: string;
  evidence: string | null;
  line_range: LineRange | null;
  patch: Patch | null;
  citations: Citation[];
  verification_status: VerificationStatus;
  agent?: AgentRole | null;
  contributing_agents?: AgentRole[];
}

export interface AgentReviewResult {
  agent: AgentRole;
  agent_name: string;
  description: string;
  status: AgentExecutionStatus;
  summary: string;
  findings: Finding[];
  finding_count: number;
  rag_context_retrieved: boolean;
  error_message?: string | null;
  error_code?: string | null;
  duration_ms?: number | null;
}

export type SupportedLanguage =
  | 'python'
  | 'java'
  | 'javascript'
  | 'typescript'
  | 'c'
  | 'cpp'
  | 'html'
  | 'css'
  | 'sql';

export interface ReviewRequest {
  code: string;
  language: SupportedLanguage;
  context?: string | null;
  review_mode?: ReviewMode;
}

export interface FindingCounts {
  critical: number;
  high: number;
  medium: number;
  low: number;
  info: number;
}

export interface ReviewResponse {
  id: string;
  submitted_at: string;
  code_hash: string;
  language: string;
  review_mode?: ReviewMode;
  summary: string;
  findings: Finding[];
  agent_results?: AgentReviewResult[];
  partial_failure?: boolean;
  deduplicated_count?: number;
  static_analysis_ran: boolean;
  rag_context_retrieved: boolean;
  finding_counts: FindingCounts;
}

export interface ReviewSummary {
  id: string;
  submitted_at: string;
  code_snippet: string;
  finding_counts: FindingCounts;
  language: string;
  review_mode?: ReviewMode;
  agent_statuses?: Record<string, AgentExecutionStatus>;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface CapabilitiesResponse {
  supported_languages: string[];
  llm_model: string;
  static_analysis_tools: string[];
  rag_enabled: boolean;
  rag_document_count: number;
  max_code_size_bytes: number;
  supported_review_modes?: ReviewMode[];
}

export interface HealthResponse {
  status: 'ok';
  version: string;
}

export interface ReadinessResponse {
  status: 'ready' | 'not_ready';
  checks: {
    mongodb: string;
    chromadb: string;
  };
}

export interface ApiErrorDetail {
  detail: string;
  code: string;
}
