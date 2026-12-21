import React from 'react';
import { formatRelativeTime } from '../api';
import type {
  GoNoGoDecision,
  RunHistoryStatus,
  ThreadSummary,
} from '../types';

interface ThreadHistorySidebarProps {
  threads: ThreadSummary[];
  activeThreadId: string | null;
  publicDemoMode: boolean;
  isCollapsed: boolean;
  isMobileOpen: boolean;
  deletingThreadId: string | null;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
  onSelectThread: (threadId: string) => void;
  onNewRun: () => void;
  onDeleteThread: (threadId: string) => void;
}

const STATUS_META: Record<
  RunHistoryStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  running: {
    label: 'Running',
    badgeClass: 'bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200',
    dotClass: 'bg-indigo-500 animate-pulse',
  },
  awaiting_approval: {
    label: 'Awaiting HITL',
    badgeClass: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
    dotClass: 'bg-amber-500',
  },
  approved: {
    label: 'Approved',
    badgeClass: 'bg-teal-50 text-teal-800 ring-1 ring-teal-200',
    dotClass: 'bg-teal-500',
  },
  exported: {
    label: 'Exported',
    badgeClass: 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200',
    dotClass: 'bg-emerald-500',
  },
  error: {
    label: 'Error',
    badgeClass: 'bg-rose-50 text-rose-800 ring-1 ring-rose-200',
    dotClass: 'bg-rose-500',
  },
};

const GONOGO_SIDEBAR_BADGE: Record<
  GoNoGoDecision,
  { label: string; className: string }
> = {
  BID: {
    label: 'BID',
    className: 'bg-emerald-100 text-emerald-900 ring-1 ring-emerald-300',
  },
  BID_WITH_PARTNER: {
    label: 'PARTNER',
    className: 'bg-amber-100 text-amber-900 ring-1 ring-amber-300',
  },
  NO_BID: {
    label: 'NO-BID',
    className: 'bg-rose-100 text-rose-900 ring-1 ring-rose-300',
  },
};

export const ThreadHistorySidebar: React.FC<ThreadHistorySidebarProps> = ({
  threads,
  activeThreadId,
  publicDemoMode,
  isCollapsed,
  isMobileOpen,
  deletingThreadId,
  onToggleCollapse,
  onCloseMobile,
  onSelectThread,
  onNewRun,
  onDeleteThread,
}) => {
  const renderListContent = (compact = false) => (
    <div className="flex h-full flex-col">
      {/* Top Action Bar */}
      <div
        className={`flex items-center border-b border-slate-200 ${
          compact ? 'flex-col gap-2 px-2 py-3' : 'justify-between gap-2 px-3.5 py-3'
        }`}
      >
        {!compact && (
          <div className="min-w-0">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-700">
              RFP Run History
            </h2>
            <p className="text-[11px] text-slate-500">
              {threads.length} saved {threads.length === 1 ? 'thread' : 'threads'}
            </p>
          </div>
        )}

        <button
          type="button"
          data-testid="sidebar-collapse-toggle"
          onClick={onToggleCollapse}
          aria-label={compact ? 'Expand run history sidebar' : 'Collapse run history sidebar'}
          title={compact ? 'Expand run history' : 'Collapse sidebar'}
          className="hidden rounded-md border border-slate-200 bg-slate-50 p-1.5 text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 lg:inline-flex"
        >
          <svg
            className="h-4 w-4"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            {compact ? (
              <path d="M9 18l6-6-6-6" />
            ) : (
              <path d="M15 18l-6-6 6-6" />
            )}
          </svg>
        </button>

        {/* Close button on mobile drawer */}
        {!compact && (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close run history drawer"
            className="inline-flex rounded-md border border-slate-200 bg-slate-50 p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden"
          >
            <svg
              className="h-4 w-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        )}
      </div>

      {/* + New RFP Run Button */}
      <div className={compact ? 'px-2 py-2.5' : 'px-3.5 py-3'}>
        <button
          type="button"
          data-testid="new-rfp-run-btn"
          onClick={() => {
            onNewRun();
            onCloseMobile();
          }}
          title="Start a new RFP analysis run"
          className={`flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 font-semibold text-white shadow-2xs transition hover:bg-indigo-500 ${
            compact ? 'p-2 text-xs' : 'px-3 py-2 text-xs'
          }`}
        >
          <span className="text-sm leading-none font-bold">+</span>
          {!compact && <span>New RFP Run</span>}
        </button>
      </div>

      {/* Thread Cards */}
      <div className="flex-1 space-y-1.5 overflow-y-auto px-2.5 pb-4">
        {threads.length === 0 ? (
          !compact && (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-3 py-6 text-center text-xs text-slate-500">
              No saved RFP runs yet. Start a sample or upload an RFP to begin.
            </div>
          )
        ) : (
          threads.map((t) => {
            const isActive = t.thread_id === activeThreadId;
            const meta = STATUS_META[t.status] ?? STATUS_META.awaiting_approval;
            const canDelete = !t.is_seeded_demo && !publicDemoMode;
            const isDeleting = deletingThreadId === t.thread_id;

            if (compact) {
              return (
                <button
                  key={t.thread_id}
                  type="button"
                  onClick={() => onSelectThread(t.thread_id)}
                  title={`${t.rfp_filename} (${meta.label})`}
                  className={`flex w-full flex-col items-center justify-center gap-1 rounded-lg border p-2 text-[10px] font-mono transition ${
                    isActive
                      ? 'border-indigo-500 bg-indigo-50 text-indigo-900 ring-1 ring-indigo-400/50'
                      : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                  }`}
                >
                  <span className={`h-2 w-2 rounded-full ${meta.dotClass}`} />
                  <span>{t.is_seeded_demo ? 'DEMO' : t.thread_id.slice(0, 4)}</span>
                </button>
              );
            }

            return (
              <div
                key={t.thread_id}
                data-testid={`thread-item-${t.thread_id}`}
                role="button"
                tabIndex={0}
                onClick={() => {
                  onSelectThread(t.thread_id);
                  onCloseMobile();
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onSelectThread(t.thread_id);
                    onCloseMobile();
                  }
                }}
                className={`group relative cursor-pointer rounded-xl border p-3 transition focus:outline-none focus:ring-2 focus:ring-indigo-500 ${
                  isActive
                    ? 'border-indigo-400 bg-indigo-50/70 shadow-2xs ring-1 ring-indigo-400/30'
                    : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                {/* Row 1: Filename + Demo badge / Delete action */}
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className="truncate text-xs font-bold text-slate-900"
                        title={t.rfp_filename}
                      >
                        {t.rfp_filename}
                      </span>
                      {t.is_seeded_demo && (
                        <span
                          data-testid={`demo-badge-${t.thread_id}`}
                          className="shrink-0 rounded bg-indigo-600 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-white"
                        >
                          Demo
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                      #{t.thread_id.slice(0, 12)}
                    </div>
                  </div>

                  {canDelete && (
                    <button
                      type="button"
                      data-testid={`thread-delete-${t.thread_id}`}
                      disabled={isDeleting}
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteThread(t.thread_id);
                      }}
                      aria-label={`Delete run ${t.rfp_filename}`}
                      title="Delete saved run"
                      className="rounded p-1 text-slate-400 opacity-75 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100 disabled:opacity-40"
                    >
                      <svg
                        className="h-3.5 w-3.5"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth={2}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M3 6h18" />
                        <path d="M8 6V4h8v2" />
                        <path d="M19 6l-1 14H6L5 6" />
                      </svg>
                    </button>
                  )}
                </div>

                {/* Row 2: Status pill + relative timestamp */}
                <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5">
                  <span
                    data-testid={`thread-status-${t.thread_id}`}
                    className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold ${meta.badgeClass}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
                    {meta.label}
                  </span>
                  <span className="text-[10px] text-slate-500">
                    {formatRelativeTime(t.updated_at)}
                  </span>
                </div>

                {/* Row 3: Go/No-Go decision + Requirement count + critical risks + estimated_usd badge */}
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px]">
                  {t.go_no_go_decision &&
                    GONOGO_SIDEBAR_BADGE[t.go_no_go_decision] && (
                      <span
                        data-testid={`thread-gonogo-${t.thread_id}`}
                        className={`rounded px-1.5 py-0.5 font-extrabold tracking-wide ${GONOGO_SIDEBAR_BADGE[t.go_no_go_decision].className}`}
                      >
                        {GONOGO_SIDEBAR_BADGE[t.go_no_go_decision].label}
                      </span>
                    )}
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-700">
                    {t.requirement_count} reqs
                  </span>
                  {t.critical_risk_count > 0 && (
                    <span className="rounded bg-rose-50 px-1.5 py-0.5 font-semibold text-rose-700 ring-1 ring-rose-200">
                      {t.critical_risk_count} crit
                    </span>
                  )}
                  <span
                    data-testid={`thread-cost-${t.thread_id}`}
                    className="ml-auto rounded bg-emerald-50/80 px-1.5 py-0.5 font-mono font-semibold text-emerald-800 ring-1 ring-emerald-200/80"
                    title="Estimated LLM token spend (USD)"
                  >
                    ${Number(t.estimated_usd ?? 0).toFixed(4)}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Collapsible Left Rail (lg+) */}
      <aside
        data-testid="thread-history-sidebar"
        aria-label="RFP Thread History"
        className={`hidden shrink-0 border-r border-slate-200 bg-white transition-all duration-200 lg:block ${
          isCollapsed ? 'w-14' : 'w-72'
        }`}
      >
        <div
          className={`sticky ${
            publicDemoMode
              ? 'top-[104px] h-[calc(100vh-104px)]'
              : 'top-[69px] h-[calc(100vh-69px)]'
          }`}
        >
          {renderListContent(isCollapsed)}
        </div>
      </aside>

      {/* Mobile / Tablet Slide-Over Drawer (< lg) */}
      {isMobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm"
            onClick={onCloseMobile}
          />
          <aside className="relative z-10 flex h-full w-80 max-w-[85vw] flex-col border-r border-slate-200 bg-white shadow-xl">
            {renderListContent(false)}
          </aside>
        </div>
      )}
    </>
  );
};
