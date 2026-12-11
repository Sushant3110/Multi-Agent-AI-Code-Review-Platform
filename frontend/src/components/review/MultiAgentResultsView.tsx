import React, { useState } from 'react';
import { Shield, Bug, Wrench, Layers, Users, CheckCircle2, AlertTriangle } from 'lucide-react';
import type {
  AgentReviewResult,
  AgentRole,
  Category,
  Finding,
  ReviewResponse,
  Severity,
} from '../../types/review';
import { AgentStatusBadge } from '../ui/Badge';
import { Alert } from '../ui/Alert';
import { FindingCard } from './FindingCard';
import { SeverityFilter } from './SeverityFilter';

interface MultiAgentResultsViewProps {
  review: ReviewResponse;
  onSelectLine?: (start: number, end: number) => void;
}

const AGENT_META: Record<
  AgentRole,
  { icon: React.ReactNode; accentBorder: string; accentBg: string }
> = {
  security: {
    icon: <Shield className="w-4 h-4 text-rose-400" aria-hidden="true" />,
    accentBorder: 'border-rose-500/30',
    accentBg: 'bg-rose-500/10',
  },
  bug_detection: {
    icon: <Bug className="w-4 h-4 text-amber-400" aria-hidden="true" />,
    accentBorder: 'border-amber-500/30',
    accentBg: 'bg-amber-500/10',
  },
  code_quality: {
    icon: <Wrench className="w-4 h-4 text-sky-400" aria-hidden="true" />,
    accentBorder: 'border-sky-500/30',
    accentBg: 'bg-sky-500/10',
  },
};

export const MultiAgentResultsView: React.FC<MultiAgentResultsViewProps> = ({
  review,
  onSelectLine,
}) => {
  const [activeTab, setActiveTab] = useState<'agents' | 'combined'>('agents');
  const [activeSeverity, setActiveSeverity] = useState<Severity | 'all'>('all');
  const [activeCategory, setActiveCategory] = useState<Category | 'all'>('all');
  const [searchQuery, setSearchQuery] = useState('');

  const agentResults: AgentReviewResult[] = review.agent_results || [];
  const failedAgents = agentResults.filter(
    (a) => a.status === 'failed' || a.status === 'timed_out'
  );

  const filteredCombined: Finding[] = review.findings.filter((f) => {
    if (activeSeverity !== 'all' && f.severity !== activeSeverity) return false;
    if (activeCategory !== 'all' && f.category !== activeCategory) return false;
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      const matches =
        f.title.toLowerCase().includes(q) ||
        f.explanation.toLowerCase().includes(q) ||
        (f.evidence && f.evidence.toLowerCase().includes(q)) ||
        (f.agent && f.agent.toLowerCase().includes(q));
      if (!matches) return false;
    }
    return true;
  });

  return (
    <div className="space-y-4" data-testid="multi-agent-results">
      {/* Partial Failure Notice */}
      {review.partial_failure && failedAgents.length > 0 && (
        <Alert
          type="warning"
          title="Partial Multi-Agent Review Completed"
          message={`${failedAgents.map((a) => a.agent_name).join(', ')} did not complete (${failedAgents
            .map((a) => a.error_message || a.status.replace('_', ' '))
            .join('; ')}). Results from the remaining specialized reviewers are shown below.`}
        />
      )}

      {/* View Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle pb-2">
        <div className="flex items-center gap-2" role="tablist" aria-label="Multi-agent result views">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'agents'}
            onClick={() => setActiveTab('agents')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'agents'
                ? 'bg-indigo-600/20 text-indigo-300 border border-indigo-500/40'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-transparent'
            }`}
          >
            <Users className="w-3.5 h-3.5" />
            <span>By Reviewer ({agentResults.length})</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'combined'}
            onClick={() => setActiveTab('combined')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'combined'
                ? 'bg-indigo-600/20 text-indigo-300 border border-indigo-500/40'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-transparent'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span>Combined Findings ({review.findings.length})</span>
          </button>
        </div>

        {(review.deduplicated_count ?? 0) > 0 && (
          <span className="text-[11px] font-mono text-slate-400">
            {review.deduplicated_count} duplicate finding
            {review.deduplicated_count === 1 ? '' : 's'} merged across agents
          </span>
        )}
      </div>

      {/* Tab 1: Three Distinct Reviewer Sections */}
      {activeTab === 'agents' && (
        <div className="space-y-5" data-testid="agent-sections-list">
          {agentResults.map((agentRes) => {
            const meta = AGENT_META[agentRes.agent] || AGENT_META.code_quality;
            const isFailed = agentRes.status === 'failed' || agentRes.status === 'timed_out';

            return (
              <section
                key={agentRes.agent}
                data-testid={`agent-section-${agentRes.agent}`}
                className="rounded-xl border border-border-subtle bg-background-card/80 overflow-hidden"
              >
                {/* Agent Section Header */}
                <div className="p-4 border-b border-border-subtle bg-background-surface/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <div
                      className={`w-9 h-9 rounded-lg ${meta.accentBg} border ${meta.accentBorder} flex items-center justify-center shrink-0 mt-0.5`}
                    >
                      {meta.icon}
                    </div>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-sm font-semibold text-slate-100">
                          {agentRes.agent_name}
                        </h3>
                        <AgentStatusBadge status={agentRes.status} />
                      </div>
                      <p className="text-xs text-slate-400 mt-0.5">{agentRes.description}</p>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {!isFailed ? (
                      <span className="px-2.5 py-1 rounded-md text-xs font-mono bg-slate-900 text-slate-300 border border-border-subtle">
                        {agentRes.finding_count} finding{agentRes.finding_count === 1 ? '' : 's'}
                      </span>
                    ) : (
                      <span className="px-2.5 py-1 rounded-md text-xs font-mono bg-red-950/50 text-red-300 border border-red-800/40">
                        Unavailable
                      </span>
                    )}
                  </div>
                </div>

                {/* Agent Section Body */}
                <div className="p-4 space-y-3">
                  {isFailed ? (
                    <div className="rounded-lg border border-red-900/40 bg-red-950/20 p-4 flex items-start gap-3 text-xs text-red-300">
                      <AlertTriangle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
                      <div className="space-y-1">
                        <div className="font-semibold text-red-200">
                          {agentRes.status === 'timed_out'
                            ? `${agentRes.agent_name} Timed Out`
                            : `${agentRes.agent_name} Failed`}
                        </div>
                        <p className="text-red-300/90">
                          {agentRes.error_message ||
                            'This reviewer encountered an error and could not complete analysis.'}
                        </p>
                      </div>
                    </div>
                  ) : agentRes.findings.length === 0 ? (
                    <div className="rounded-lg border border-emerald-900/30 bg-emerald-950/15 p-4 flex items-center gap-2.5 text-xs text-emerald-300">
                      <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                      <span>
                        {agentRes.summary ||
                          `No issues detected within ${agentRes.agent_name} scope.`}
                      </span>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {agentRes.summary && (
                        <p className="text-xs text-slate-400 leading-relaxed bg-background-surface/30 px-3 py-2 rounded-lg border border-border-subtle/50">
                          {agentRes.summary}
                        </p>
                      )}
                      {agentRes.findings.map((finding) => (
                        <FindingCard
                          key={finding.id}
                          finding={finding}
                          onSelectLine={onSelectLine}
                        />
                      ))}
                    </div>
                  )}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {/* Tab 2: Combined Findings View */}
      {activeTab === 'combined' && (
        <div className="space-y-4" data-testid="combined-findings-view">
          <SeverityFilter
            counts={review.finding_counts}
            total={review.findings.length}
            activeSeverity={activeSeverity}
            activeCategory={activeCategory}
            searchQuery={searchQuery}
            onSelectSeverity={setActiveSeverity}
            onSelectCategory={setActiveCategory}
            onSearchChange={setSearchQuery}
          />

          {review.findings.length === 0 ? (
            <div className="rounded-xl border border-emerald-900/40 bg-emerald-950/20 p-8 text-center space-y-2">
              <div className="w-10 h-10 rounded-full bg-emerald-900/40 border border-emerald-700/50 flex items-center justify-center mx-auto text-emerald-400">
                <CheckCircle2 className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-semibold text-emerald-200">Clean Code Verified</h3>
              <p className="text-xs text-emerald-400/80 max-w-sm mx-auto">
                No substantiated security, bug, or code quality issues were reported by completed reviewers.
              </p>
            </div>
          ) : filteredCombined.length === 0 ? (
            <div className="rounded-xl border border-border-subtle bg-background-card p-8 text-center text-xs text-slate-400">
              <span>No findings match the current filter or search criteria.</span>
            </div>
          ) : (
            <div className="space-y-4" data-testid="combined-findings-list">
              {filteredCombined.map((finding) => (
                <FindingCard
                  key={finding.id}
                  finding={finding}
                  onSelectLine={onSelectLine}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
