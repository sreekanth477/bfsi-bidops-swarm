import React from 'react';
import type { HealthResponse } from '../types';

interface HeaderProps {
  health: HealthResponse | null;
  healthError: boolean;
  activeRfpName: string | null;
  threadId: string | null;
  threadCount: number;
  onToggleMobileSidebar: () => void;
  onOpenSeededDemo: () => void;
  onResetRun: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  health,
  healthError,
  activeRfpName,
  threadId,
  threadCount,
  onToggleMobileSidebar,
  onOpenSeededDemo,
  onResetRun,
}) => {
  const isPublicDemo = Boolean(health?.public_demo_mode);
  const seededId = health?.seeded_demo_thread_id ?? null;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-white shadow-sm">
      {isPublicDemo && (
        <div
          data-testid="public-demo-banner"
          className="border-b border-indigo-500/30 bg-gradient-to-r from-indigo-950 via-slate-900 to-indigo-950 px-4 py-1.5 text-xs text-indigo-100 sm:px-6"
        >
          <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="inline-flex h-2 w-2 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.9)]" />
              <span>
                Public Interactive Demo &middot; Deterministic Offline Engine ($0 API cost) &middot; Edit Fit-Gap rows and test Excel/Word exports
              </span>
            </div>

            {seededId && (
              <button
                type="button"
                data-testid="open-seeded-demo-btn"
                onClick={onOpenSeededDemo}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                  threadId === seededId
                    ? 'border border-indigo-400/40 bg-indigo-500/20 text-indigo-200 hover:bg-indigo-500/30'
                    : 'bg-indigo-500 text-white shadow-2xs hover:bg-indigo-400'
                }`}
              >
                Open Seeded Demo
              </button>
            )}
          </div>
        </div>
      )}

      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
        <div className="flex items-center gap-3">
          {/* Mobile / Tablet Sidebar Toggle */}
          <button
            type="button"
            data-testid="mobile-sidebar-toggle"
            onClick={onToggleMobileSidebar}
            aria-label="Toggle RFP run history sidebar"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-2 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-700 lg:hidden"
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
              <path d="M4 6h16M4 12h16M4 18h10" />
            </svg>
            <span>Runs</span>
            {threadCount > 0 && (
              <span className="rounded bg-indigo-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                {threadCount}
              </span>
            )}
          </button>

          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-indigo-600 shadow-inner ring-1 ring-indigo-400/40">
            <svg
              className="h-5 w-5 text-white"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M3 21h18" />
              <path d="M3 10h18" />
              <path d="M5 6l7-3 7 3" />
              <path d="M4 10v11" />
              <path d="M20 10v11" />
              <path d="M8 14v3" />
              <path d="M12 14v3" />
              <path d="M16 14v3" />
            </svg>
          </div>

          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-lg font-bold tracking-tight text-white sm:text-xl">
                BFSI BidOps Swarm
              </h1>
              <span className="hidden rounded border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-indigo-200 sm:inline-block">
                Enterprise Workbench
              </span>
            </div>
            <p className="text-xs text-slate-300 sm:text-sm">
              4-Agent Banking RFP &amp; Solution Architecture Accelerator
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {activeRfpName && (
            <div className="flex items-center gap-2 rounded-md border border-slate-700 bg-slate-800/90 px-3 py-1.5 text-xs">
              <span className="font-medium text-slate-400">RFP:</span>
              <span className="max-w-[200px] truncate font-semibold text-slate-100">
                {activeRfpName}
              </span>
              {threadId && (
                <span className="rounded bg-slate-700 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                  #{threadId.slice(0, 8)}
                </span>
              )}
            </div>
          )}

          {/* Live API Health + MOCK_LLM Mode Badge */}
          <div className="flex items-center gap-2 rounded-md border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs">
            <span
              className={`h-2 w-2 rounded-full ${
                healthError
                  ? 'bg-rose-400'
                  : health
                    ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]'
                    : 'bg-amber-400 animate-pulse'
              }`}
            />
            <span className="font-medium text-slate-200">
              {healthError
                ? 'Backend Offline'
                : health
                  ? 'API Connected'
                  : 'Checking API...'}
            </span>

            {health && (
              <>
                <span className="text-slate-600">|</span>
                <span
                  className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${
                    health.mock_llm
                      ? 'bg-amber-500/20 text-amber-200 ring-1 ring-amber-400/30'
                      : 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-400/30'
                  }`}
                >
                  {health.mock_llm ? 'MOCK_LLM: TRUE' : 'GEMINI LIVE'}
                </span>
                {typeof health.kb_indexed === 'number' && (
                  <span className="hidden rounded bg-slate-700/80 px-1.5 py-0.5 font-mono text-[11px] text-slate-300 md:inline">
                    KB: {health.kb_indexed} chunks
                  </span>
                )}
              </>
            )}
          </div>

          {threadId && (
            <button
              type="button"
              onClick={onResetRun}
              className="rounded-md border border-slate-600 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:bg-slate-700"
            >
              New Run
            </button>
          )}
        </div>
      </div>
    </header>
  );
};
