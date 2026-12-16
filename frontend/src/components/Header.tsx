import React from 'react';
import type { HealthResponse, ThreadSummary } from '../types';

interface HeaderProps {
  health: HealthResponse | null;
  healthError: boolean;
  activeRfpName: string | null;
  threadId: string | null;
  recentThreads: ThreadSummary[];
  onSelectThread: (id: string) => void;
  onResetRun: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  health,
  healthError,
  activeRfpName,
  threadId,
  recentThreads,
  onSelectThread,
  onResetRun,
}) => {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-white shadow-sm">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
        <div className="flex items-center gap-3.5">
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
          {recentThreads.length > 0 && (
            <label className="flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/90 px-2.5 py-1 text-xs text-slate-300">
              <span className="hidden text-slate-400 sm:inline">Runs:</span>
              <select
                aria-label="Recent RFP Runs"
                data-testid="recent-runs-select"
                value={threadId ?? ''}
                onChange={(e) => {
                  const chosen = e.target.value;
                  if (chosen) onSelectThread(chosen);
                }}
                className="max-w-[180px] bg-transparent text-xs font-medium text-slate-100 focus:outline-none"
              >
                <option value="" className="bg-slate-900 text-slate-300">
                  Switch saved run...
                </option>
                {recentThreads.map((t) => (
                  <option
                    key={t.thread_id}
                    value={t.thread_id}
                    className="bg-slate-900 text-slate-100"
                  >
                    #{t.thread_id.slice(0, 6)} · {t.rfp_name} ({t.status})
                  </option>
                ))}
              </select>
            </label>
          )}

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
