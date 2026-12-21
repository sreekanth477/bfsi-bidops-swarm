import React, { useState } from 'react';
import { formatElapsed } from '../api';
import type {
  StageState,
  WorkflowLifecycle,
} from '../hooks/useRunStream';
import {
  PIPELINE_STAGES,
  type PipelineNodeName,
  type StepEvent,
  type ThreadRunStatus,
} from '../types';

interface PipelineTrackerProps {
  stages: Record<PipelineNodeName, StageState>;
  events: StepEvent[];
  lifecycle: WorkflowLifecycle;
  revisionLoopCount: number;
  stateRevisionCount?: number;
  backendStatus?: ThreadRunStatus | null;
  isHaltedNoBid?: boolean;
  errorMessage: string | null;
}

const STAGE_META: Record<
  PipelineNodeName,
  { title: string; subtitle: string; modelTier: string }
> = {
  rfp_decomposer: {
    title: 'Decomposer',
    subtitle: 'Table & clause extraction',
    modelTier: 'Fast · Flash',
  },
  bid_qualifier: {
    title: 'Go/No-Go',
    subtitle: 'Scorecard & pre-bid Q&A',
    modelTier: 'Fast · Flash',
  },
  fit_gap_agent: {
    title: 'Fit-Gap',
    subtitle: 'Banking-RAG grounding',
    modelTier: 'Reasoning · Pro',
  },
  safe_architect: {
    title: 'SAFe Architect',
    subtitle: 'Mermaid & PI estimation',
    modelTier: 'Reasoning · Pro',
  },
  red_team_reviewer: {
    title: 'Red-Team',
    subtitle: 'Regulatory & delivery audit',
    modelTier: 'Reasoning · Pro',
  },
};

function formatSummaryEntries(
  summary: Record<string, unknown>,
): Array<{ label: string; value: string }> {
  const entries: Array<{ label: string; value: string }> = [];
  for (const [k, v] of Object.entries(summary)) {
    if (v === null || v === undefined) continue;
    if (typeof v === 'object') continue;
    const cleanLabel = k.replace(/_/g, ' ');
    entries.push({ label: cleanLabel, value: String(v) });
  }
  return entries.slice(0, 5);
}

export const PipelineTracker: React.FC<PipelineTrackerProps> = ({
  stages,
  events,
  lifecycle,
  revisionLoopCount,
  stateRevisionCount,
  backendStatus,
  isHaltedNoBid = false,
  errorMessage,
}) => {
  const [showEventLog, setShowEventLog] = useState<boolean>(false);

  const hasRevisionLoop =
    revisionLoopCount >= 1 || (stateRevisionCount ?? 0) >= 2;

  const haltedNoBid = lifecycle === 'halted_no_bid' || isHaltedNoBid;

  const isAwaitingHitl =
    !haltedNoBid &&
    (lifecycle === 'interrupted' ||
      (backendStatus === 'awaiting_approval' && lifecycle !== 'export_ready'));

  const isExportReady =
    !haltedNoBid &&
    (lifecycle === 'export_ready' || backendStatus === 'completed');

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      {/* Tracker Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-sm font-bold uppercase tracking-wider text-slate-800">
            Live LangGraph Swarm Pipeline
          </h2>
          {hasRevisionLoop && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              Revision Loop (1/1)
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={() => setShowEventLog((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
        >
          <span>SSE Event Log ({events.length})</span>
          <span aria-hidden="true">{showEventLog ? '▾' : '▸'}</span>
        </button>
      </div>

      {/* 5-Stage Cards */}
      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-5">
        {PIPELINE_STAGES.map((nodeName, idx) => {
          const stage = stages[nodeName];
          const meta = STAGE_META[nodeName];
          const metrics = formatSummaryEntries(stage.summary);
          const showStageRevision =
            nodeName === 'safe_architect' && hasRevisionLoop;

          const completedBySnapshot =
            haltedNoBid
              ? nodeName === 'rfp_decomposer' || nodeName === 'bid_qualifier'
              : isAwaitingHitl || isExportReady;

          const effectiveStatus =
            completedBySnapshot && stage.status === 'pending'
              ? 'completed'
              : stage.status;

          const cardStyles =
            effectiveStatus === 'completed'
              ? 'border-emerald-200 bg-emerald-50/40'
              : effectiveStatus === 'running'
                ? 'border-indigo-400 bg-indigo-50/50 ring-2 ring-indigo-500/15'
                : effectiveStatus === 'error'
                  ? 'border-rose-300 bg-rose-50/50'
                  : 'border-slate-200 bg-slate-50/60';

          return (
            <div
              key={nodeName}
              data-testid={`stage-${nodeName}`}
              className={`relative flex flex-col justify-between rounded-xl border p-3.5 transition ${cardStyles}`}
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold text-slate-400">
                    0{idx + 1}
                  </span>
                  <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                    {meta.modelTier}
                  </span>
                </div>

                <div className="mt-1.5 flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-900">
                    {meta.title}
                  </h3>
                  <StatusPill status={effectiveStatus} />
                </div>
                <p className="text-xs text-slate-500">{meta.subtitle}</p>

                {showStageRevision && (
                  <div className="mt-2">
                    <span className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-100/80 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                      &#8635; Revision Loop (1/1)
                    </span>
                  </div>
                )}

                {metrics.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1">
                    {metrics.map((m) => (
                      <span
                        key={m.label}
                        className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] text-slate-700"
                      >
                        <span className="text-slate-500">{m.label}:</span>{' '}
                        <strong className="font-mono font-semibold text-slate-900">
                          {m.value}
                        </strong>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="mt-3 flex items-center justify-between border-t border-slate-200/70 pt-2 text-[11px] text-slate-500">
                <span>Elapsed</span>
                <span className="font-mono font-semibold text-slate-700">
                  {formatElapsed(stage.elapsedMs)}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* HITL / Completion / Error Status Banners */}
      {isAwaitingHitl && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-amber-950">
          <div className="flex items-center gap-2.5">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-amber-500 text-xs font-bold text-white">
              !
            </span>
            <div>
              <p className="text-sm font-bold">
                Awaiting Architect HITL Review
              </p>
              <p className="text-xs text-amber-800">
                LangGraph checkpoint paused after Red-Team verification
                (Guardrail #4). Inspect or override Fit-Gap scores and add
                architect notes below before generating deliverables.
              </p>
            </div>
          </div>
          <span className="rounded-md bg-amber-200/70 px-2.5 py-1 font-mono text-xs font-semibold text-amber-950">
            checkpoint: human_review
          </span>
        </div>
      )}

      {isExportReady && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-emerald-950">
          <div className="flex items-center gap-2.5">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-xs font-bold text-white">
              &#10003;
            </span>
            <div>
              <p className="text-sm font-bold">
                Approved &amp; Deliverables Ready
              </p>
              <p className="text-xs text-emerald-800">
                Human-approved Fit-Gap matrix committed to SQLite checkpoint.
                RTM (.xlsx) and Executive Brief (.docx) are ready for download.
              </p>
            </div>
          </div>
          <span className="rounded-md bg-emerald-200/70 px-2.5 py-1 font-mono text-xs font-semibold text-emerald-950">
            status: export_ready
          </span>
        </div>
      )}

      {haltedNoBid && (
        <div
          data-testid="halted-nobid-banner"
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-rose-950"
        >
          <div className="flex items-center gap-2.5">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-rose-600 text-xs font-bold text-white">
              &times;
            </span>
            <div>
              <p className="text-sm font-bold">
                Early Gate Halt — NO-BID Qualification
              </p>
              <p className="text-xs text-rose-800">
                Pipeline halted cleanly after Node 0 (Go/No-Go) because{' '}
                <code className="font-mono">stop_on_no_bid</code> was enabled,
                saving reasoning-tier tokens. Pre-Bid Clarification Q&amp;A
                (.xlsx) remains available below.
              </p>
            </div>
          </div>
          <span className="rounded-md bg-rose-200/70 px-2.5 py-1 font-mono text-xs font-semibold text-rose-950">
            status: halted_no_bid
          </span>
        </div>
      )}

      {lifecycle === 'error' && (
        <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-900">
          <strong>Pipeline Error:</strong>{' '}
          {errorMessage ?? 'An unexpected error occurred during execution.'}
        </div>
      )}

      {/* Collapsible Live Event Log */}
      {showEventLog && (
        <div className="mt-4 rounded-lg border border-slate-200 bg-slate-900 p-3 text-xs text-slate-200">
          <div className="mb-2 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <span>SSE Stream Events (/api/rfp/stream)</span>
            <span>{events.length} events</span>
          </div>
          {events.length === 0 ? (
            <p className="font-mono text-xs text-slate-400">
              Waiting for SSE step events...
            </p>
          ) : (
            <div className="max-h-44 space-y-1 overflow-y-auto font-mono text-[11px]">
              {events.map((ev, index) => (
                <div
                  key={`${ev.node}-${ev.status}-${index}`}
                  className="flex flex-wrap items-center gap-2 rounded px-1.5 py-0.5 hover:bg-slate-800"
                >
                  <span className="text-slate-500">
                    #{String(index + 1).padStart(2, '0')}
                  </span>
                  <span className="font-semibold text-indigo-300">
                    {ev.node}
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.2 ${
                      ev.status === 'completed' || ev.status === 'export_ready'
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : ev.status === 'interrupted'
                          ? 'bg-amber-500/20 text-amber-300'
                          : ev.status === 'error'
                            ? 'bg-rose-500/20 text-rose-300'
                            : 'bg-sky-500/20 text-sky-300'
                    }`}
                  >
                    {ev.status}
                  </span>
                  <span className="text-slate-400">
                    {formatElapsed(ev.elapsed_ms)}
                  </span>
                  {Object.keys(ev.summary ?? {}).length > 0 && (
                    <span className="truncate text-slate-300">
                      {JSON.stringify(ev.summary)}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
};

const StatusPill: React.FC<{
  status: 'pending' | 'running' | 'completed' | 'error';
}> = ({ status }) => {
  if (status === 'running') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800">
        <span className="h-2 w-2 animate-spin rounded-full border border-indigo-600 border-t-transparent" />
        Running
      </span>
    );
  }
  if (status === 'completed') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
        <span>&#10003;</span>
        Done
      </span>
    );
  }
  if (status === 'error') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-800">
        Error
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-slate-200/80 px-2 py-0.5 text-[11px] font-medium text-slate-600">
      Pending
    </span>
  );
};
