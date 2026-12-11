import React, { useEffect, useState, useCallback } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, CheckCircle2 } from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import type { Category, Finding, ReviewResponse, Severity } from '../types/review';
import { ReviewSummaryCard } from '../components/review/ReviewSummaryCard';
import { MultiAgentResultsView } from '../components/review/MultiAgentResultsView';
import { SeverityFilter } from '../components/review/SeverityFilter';
import { FindingCard } from '../components/review/FindingCard';
import { Alert } from '../components/ui/Alert';
import { FindingCardSkeleton, ReviewSummarySkeleton } from '../components/ui/Skeleton';

export const ReviewDetailPage: React.FC = () => {
  const { reviewId } = useParams<{ reviewId: string }>();
  const [review, setReview] = useState<ReviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ status: number; code: string; message: string } | null>(null);

  const [activeSeverity, setActiveSeverity] = useState<Severity | 'all'>('all');
  const [activeCategory, setActiveCategory] = useState<Category | 'all'>('all');
  const [searchQuery, setSearchQuery] = useState('');

  const fetchReview = useCallback(async () => {
    if (!reviewId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await apiClient.getReview(reviewId);
      setReview(result);
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ status: err.status, code: err.code, message: err.detail });
      } else {
        setError({
          status: 0,
          code: 'FETCH_ERROR',
          message: err instanceof Error ? err.message : 'Failed to load review details.',
        });
      }
    } finally {
      setLoading(false);
    }
  }, [reviewId]);

  useEffect(() => {
    fetchReview();
  }, [fetchReview]);

  const filteredFindings: Finding[] = review
    ? review.findings.filter((f) => {
        if (activeSeverity !== 'all' && f.severity !== activeSeverity) return false;
        if (activeCategory !== 'all' && f.category !== activeCategory) return false;
        if (searchQuery.trim()) {
          const q = searchQuery.toLowerCase();
          return (
            f.title.toLowerCase().includes(q) ||
            f.explanation.toLowerCase().includes(q) ||
            (f.evidence ? f.evidence.toLowerCase().includes(q) : false)
          );
        }
        return true;
      })
    : [];

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      <div className="flex items-center justify-between gap-4 border-b border-border-subtle pb-3">
        <Link
          to="/history"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-300 hover:text-indigo-300 transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>Back to Review History</span>
        </Link>
        {review && (
          <span className="font-mono text-xs text-slate-400">
            Language: <strong className="text-slate-200">{review.language}</strong>
          </span>
        )}
      </div>

      {loading && (
        <div className="space-y-4">
          <ReviewSummarySkeleton />
          <FindingCardSkeleton />
        </div>
      )}

      {error && (
        <Alert
          type="error"
          title="Unable to Load Review"
          message={error.message}
          code={error.code}
          onRetry={fetchReview}
        />
      )}

      {!loading && !error && review && (
        <div className="space-y-4">
          <ReviewSummaryCard review={review} />
          {review.review_mode === 'multi_agent' &&
          review.agent_results &&
          review.agent_results.length > 0 ? (
            <MultiAgentResultsView review={review} />
          ) : (
            <>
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
                  <CheckCircle2 className="w-6 h-6 text-emerald-400 mx-auto" />
                  <h3 className="text-sm font-semibold text-emerald-200">Clean Code Verified</h3>
                </div>
              ) : (
                <div className="space-y-4">
                  {filteredFindings.map((finding) => (
                    <FindingCard key={finding.id} finding={finding} />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};
