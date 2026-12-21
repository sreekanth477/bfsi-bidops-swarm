import React, { useMemo, useState } from 'react';
import type {
  Citation,
  ClarificationPriority,
  ClarificationQuestion,
} from '../types';
import { CitationBadge } from './CitationBadge';

interface ClarificationsPanelProps {
  questions: ClarificationQuestion[];
  isDownloading: boolean;
  downloadError: string | null;
  onDownload: () => void;
  onInspectCitation: (citation: Citation) => void;
}

const PRIORITY_BADGE: Record<ClarificationPriority, string> = {
  Blocker: 'bg-rose-100 text-rose-900 ring-1 ring-rose-300',
  High: 'bg-amber-100 text-amber-900 ring-1 ring-amber-300',
  Medium: 'bg-sky-100 text-sky-900 ring-1 ring-sky-300',
};

export const ClarificationsPanel: React.FC<ClarificationsPanelProps> = ({
  questions,
  isDownloading,
  downloadError,
  onDownload,
  onInspectCitation,
}) => {
  const [priorityFilter, setPriorityFilter] = useState<
    'All' | ClarificationPriority
  >('All');

  const counts = useMemo(() => {
    const c = { All: questions.length, Blocker: 0, High: 0, Medium: 0 };
    for (const q of questions) {
      if (q.priority in c) {
        c[q.priority] += 1;
      }
    }
    return c;
  }, [questions]);

  const filtered = useMemo(() => {
    if (priorityFilter === 'All') return questions;
    return questions.filter((q) => q.priority === priorityFilter);
  }, [questions, priorityFilter]);

  return (
    <section
      data-testid="clarifications-panel"
      className="rounded-xl border border-slate-200 bg-white shadow-xs"
    >
      {/* Header + Download Action */}
      <div className="flex flex-col gap-3 border-b border-slate-200 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-base font-bold text-slate-900">
                Pre-Bid Vendor Clarification Questions
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                {questions.length} Questions
              </span>
              {counts.Blocker > 0 && (
                <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-bold text-rose-900 ring-1 ring-rose-300">
                  {counts.Blocker} Blockers
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Client-ready Q&amp;A workbook unlocked immediately after Node 0
              qualification — exportable prior to final HITL proposal sign-off.
            </p>
          </div>

          <button
            type="button"
            data-testid="download-clarifications-btn"
            disabled={isDownloading || questions.length === 0}
            onClick={onDownload}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white shadow-2xs transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <svg
              className="h-4 w-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              aria-hidden="true"
            >
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
            <span>
              {isDownloading
                ? 'Generating Workbook...'
                : 'Download Pre-Bid Q&A (.xlsx)'}
            </span>
          </button>
        </div>

        {downloadError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-900">
            <strong>Download Failed:</strong> {downloadError}
          </div>
        )}

        {/* Priority Filter Pills */}
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          {(['All', 'Blocker', 'High', 'Medium'] as const).map((prio) => {
            const active = priorityFilter === prio;
            return (
              <button
                key={prio}
                type="button"
                data-testid={`clarification-filter-${prio.toLowerCase()}`}
                onClick={() => setPriorityFilter(prio)}
                className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                  active
                    ? 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {prio} ({counts[prio]})
              </button>
            );
          })}
        </div>
      </div>

      {/* Table */}
      {filtered.length === 0 ? (
        <div className="p-8 text-center text-xs text-slate-500">
          No clarification questions match the selected priority filter.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-600">
                <th className="px-4 py-3">Q-ID</th>
                <th className="px-4 py-3">Citation</th>
                <th className="px-4 py-3">Priority</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Ambiguity / Gap Detected</th>
                <th className="px-4 py-3">Proposed Question for Bank</th>
                <th className="px-4 py-3">Impact on Scope / Pricing</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filtered.map((q) => (
                <tr
                  key={q.q_id}
                  data-testid={`clarification-row-${q.q_id}`}
                  className="align-top transition hover:bg-slate-50/80"
                >
                  <td className="whitespace-nowrap px-4 py-3.5 font-mono font-bold text-slate-900">
                    {q.q_id}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <CitationBadge
                      citation={{ req_id: q.req_id, page_ref: q.page_ref }}
                      onInspect={onInspectCitation}
                    />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <span
                      className={`inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-bold ${PRIORITY_BADGE[q.priority]}`}
                    >
                      {q.priority}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 font-medium text-slate-700">
                    {q.category}
                  </td>
                  <td className="max-w-xs px-4 py-3.5 leading-relaxed text-slate-700">
                    {q.ambiguity_detected}
                  </td>
                  <td className="max-w-md px-4 py-3.5 font-medium leading-relaxed text-slate-900">
                    {q.proposed_question}
                  </td>
                  <td className="max-w-xs px-4 py-3.5 leading-relaxed text-slate-600">
                    {q.impact_if_unanswered}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};
