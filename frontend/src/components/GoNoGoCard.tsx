import React from 'react';
import type {
  Citation,
  GoNoGoAssessment,
  GoNoGoDecision,
  RequirementItem,
} from '../types';

interface GoNoGoCardProps {
  assessment: GoNoGoAssessment;
  requirements: RequirementItem[];
  clarificationCount: number;
  blockerQuestionCount: number;
  isDownloadingClarifications: boolean;
  onDownloadClarifications: () => void;
  onOpenClarificationsTab: () => void;
  onInspectCitation: (citation: Citation) => void;
}

const DECISION_STYLE: Record<
  GoNoGoDecision,
  {
    label: string;
    pillClass: string;
    borderClass: string;
    scoreClass: string;
  }
> = {
  BID: {
    label: 'BID',
    pillClass: 'bg-emerald-600 text-white ring-1 ring-emerald-700/30',
    borderClass: 'border-emerald-200',
    scoreClass: 'text-emerald-700',
  },
  BID_WITH_PARTNER: {
    label: 'BID WITH PARTNER',
    pillClass: 'bg-amber-500 text-slate-950 ring-1 ring-amber-600/30',
    borderClass: 'border-amber-200',
    scoreClass: 'text-amber-700',
  },
  NO_BID: {
    label: 'NO-BID',
    pillClass: 'bg-rose-600 text-white ring-1 ring-rose-700/30',
    borderClass: 'border-rose-300',
    scoreClass: 'text-rose-700',
  },
};

function barColorClass(score: number): string {
  if (score >= 78) return 'bg-emerald-500';
  if (score >= 55) return 'bg-amber-500';
  return 'bg-rose-500';
}

export const GoNoGoCard: React.FC<GoNoGoCardProps> = ({
  assessment,
  requirements,
  clarificationCount,
  blockerQuestionCount,
  isDownloadingClarifications,
  onDownloadClarifications,
  onOpenClarificationsTab,
  onInspectCitation,
}) => {
  const style = DECISION_STYLE[assessment.decision] ?? DECISION_STYLE.BID;
  const reqPageById = new Map<string, string>();
  for (const r of requirements) {
    reqPageById.set(r.req_id, r.page_ref);
  }

  return (
    <section
      data-testid="gonogo-card"
      className={`rounded-xl border ${style.borderClass} bg-white p-5 shadow-xs`}
    >
      {/* Top Row: Decision Pill + Composite Score + Effort Tier + Quick Actions */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Executive Bid Qualification (Node 0)
            </span>
            <span
              data-testid="gonogo-decision-pill"
              className={`inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-extrabold tracking-wide ${style.pillClass}`}
            >
              {style.label}
            </span>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-700">
              Effort Tier: <strong>{assessment.estimated_effort_tier}</strong>
            </span>
          </div>
          <p className="max-w-3xl text-xs leading-relaxed text-slate-600 sm:text-sm">
            {assessment.executive_rationale}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="rounded-lg border border-slate-200 bg-slate-50/80 px-3.5 py-2 text-right">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Composite Score
            </div>
            <div className="flex items-baseline justify-end gap-1">
              <span
                data-testid="gonogo-composite-score"
                className={`font-mono text-2xl font-extrabold ${style.scoreClass}`}
              >
                {assessment.composite_score.toFixed(1)}
              </span>
              <span className="font-mono text-xs text-slate-400">/ 100</span>
            </div>
          </div>

          {clarificationCount > 0 && (
            <div className="flex flex-col gap-1.5">
              <button
                type="button"
                data-testid="gonogo-download-clarifications-btn"
                disabled={isDownloadingClarifications}
                onClick={onDownloadClarifications}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-bold text-indigo-900 transition hover:bg-indigo-100 disabled:opacity-60"
              >
                <span>
                  {isDownloadingClarifications
                    ? 'Preparing .xlsx...'
                    : 'Download Pre-Bid Q&A (.xlsx)'}
                </span>
              </button>
              <button
                type="button"
                onClick={onOpenClarificationsTab}
                className="text-right text-[11px] font-semibold text-indigo-700 hover:underline"
              >
                View {clarificationCount} Q&amp;A items ({blockerQuestionCount}{' '}
                blockers) &rarr;
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Mandatory Blockers Callout (when present) */}
      {assessment.mandatory_blockers.length > 0 && (
        <div
          data-testid="gonogo-blockers-alert"
          className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-900"
        >
          <div className="font-bold uppercase tracking-wider text-rose-800">
            Mandatory Bid Blockers ({assessment.mandatory_blockers.length})
          </div>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {assessment.mandatory_blockers.map((blk, i) => (
              <li key={i}>{blk}</li>
            ))}
          </ul>
        </div>
      )}

      {/* 5 Weighted Dimension Horizontal Bars */}
      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-5">
        {assessment.dimensions.map((dim) => (
          <div
            key={dim.name}
            title={dim.rationale}
            className="flex flex-col justify-between rounded-lg border border-slate-200 bg-slate-50/60 p-3"
          >
            <div>
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-bold text-slate-800">
                  {dim.name}
                </span>
                <span className="font-mono text-[11px] font-semibold text-slate-500">
                  {Math.round(dim.weight * 100)}%
                </span>
              </div>

              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-200">
                  <div
                    style={{
                      width: `${Math.max(0, Math.min(100, dim.score))}%`,
                    }}
                    className={`h-full rounded-full ${barColorClass(dim.score)}`}
                  />
                </div>
                <span className="font-mono text-xs font-bold text-slate-900">
                  {dim.score}
                </span>
              </div>

              <p className="mt-2 line-clamp-3 text-[11px] leading-snug text-slate-600">
                {dim.rationale}
              </p>
            </div>

            {dim.evidence_refs.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1 border-t border-slate-200/70 pt-1.5">
                {dim.evidence_refs.map((reqId) => {
                  const pageRef = reqPageById.get(reqId) ?? '1';
                  return (
                    <button
                      key={reqId}
                      type="button"
                      onClick={() =>
                        onInspectCitation({ req_id: reqId, page_ref: pageRef })
                      }
                      className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 ring-1 ring-slate-200 transition hover:bg-indigo-50"
                    >
                      {reqId}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
};
