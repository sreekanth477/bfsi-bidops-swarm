import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  approveAndExport,
  deleteThread,
  downloadClarifications,
  fetchHealth,
  fetchThreads,
  fetchThreadState,
  getExportUrl,
  startFileUploadRun,
  startSampleRun,
} from './api';
import { ApproveBar } from './components/ApproveBar';
import { ArchitecturePreview } from './components/ArchitecturePreview';
import { CitationDrawer } from './components/CitationDrawer';
import { ClarificationsPanel } from './components/ClarificationsPanel';
import {
  FitGapTable,
  type LocalRowDraft,
} from './components/FitGapTable';
import { GoNoGoCard } from './components/GoNoGoCard';
import { Header } from './components/Header';
import { PiBacklog } from './components/PiBacklog';
import { PipelineTracker } from './components/PipelineTracker';
import { RiskRegister } from './components/RiskRegister';
import { ThreadHistorySidebar } from './components/ThreadHistorySidebar';
import { UploadPanel } from './components/UploadPanel';
import { useRunStream } from './hooks/useRunStream';
import type {
  BidOpsState,
  Citation,
  CitationInspectionTarget,
  FitGapEdit,
  FitScore,
  HealthResponse,
  ThreadRunStatus,
  ThreadSummary,
} from './types';

const LAST_THREAD_STORAGE_KEY = 'bidops_last_thread';
const SIDEBAR_COLLAPSED_STORAGE_KEY = 'bidops_sidebar_collapsed';
const VALID_THREAD_RE = /^[A-Za-z0-9_-]{1,64}$/;

function getUrlThreadId(): string | null {
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get('thread');
    if (fromUrl && VALID_THREAD_RE.test(fromUrl)) {
      return fromUrl;
    }
  } catch {
    // ignore URL errors
  }
  return null;
}

function getStoredThreadId(): string | null {
  try {
    const stored = window.localStorage.getItem(LAST_THREAD_STORAGE_KEY);
    if (stored && VALID_THREAD_RE.test(stored)) {
      return stored;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function syncThreadInUrl(id: string | null) {
  try {
    const url = new URL(window.location.href);
    if (id) {
      url.searchParams.set('thread', id);
      window.localStorage.setItem(LAST_THREAD_STORAGE_KEY, id);
    } else {
      url.searchParams.delete('thread');
      window.localStorage.removeItem(LAST_THREAD_STORAGE_KEY);
    }
    window.history.replaceState({}, '', url.toString());
  } catch {
    // ignore history errors
  }
}

type WorkbenchTab =
  | 'overview'
  | 'fitgap'
  | 'clarifications'
  | 'architecture'
  | 'risks';

function normalizeExportUrl(
  threadId: string,
  format: 'xlsx' | 'docx',
  candidate?: string,
): string {
  if (
    candidate &&
    (candidate.startsWith('/api/') ||
      candidate.startsWith('http://') ||
      candidate.startsWith('https://'))
  ) {
    return candidate;
  }
  return getExportUrl(threadId, format);
}

function triggerFileDownload(url: string, suggestedFilename: string) {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.setAttribute('download', suggestedFilename);
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  window.setTimeout(() => {
    anchor.remove();
  }, 1000);
}

export const App: React.FC = () => {
  const initialUrlThreadRef = useRef<string | null>(getUrlThreadId());
  const initialStoredThreadRef = useRef<string | null>(getStoredThreadId());
  const initialResolvedRef = useRef<boolean>(initialUrlThreadRef.current !== null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<boolean>(false);

  const [threadId, setThreadId] = useState<string | null>(
    () => initialUrlThreadRef.current,
  );
  const [recentThreads, setRecentThreads] = useState<ThreadSummary[]>([]);
  const [deletingThreadId, setDeletingThreadId] = useState<string | null>(null);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(SIDEBAR_COLLAPSED_STORAGE_KEY) === '1';
    } catch {
      return false;
    }
  });
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState<boolean>(false);
  const [isStartingRun, setIsStartingRun] = useState<boolean>(false);
  const [startError, setStartError] = useState<string | null>(null);

  const [bidOpsState, setBidOpsState] = useState<BidOpsState | null>(null);
  const [backendStatus, setBackendStatus] = useState<ThreadRunStatus | null>(
    null,
  );
  const [isLoadingState, setIsLoadingState] = useState<boolean>(false);
  const [stateLoadError, setStateLoadError] = useState<string | null>(null);

  const [drafts, setDrafts] = useState<Record<string, LocalRowDraft>>({});
  const [activeTab, setActiveTab] = useState<WorkbenchTab>('overview');
  const [inspectedTarget, setInspectedTarget] =
    useState<CitationInspectionTarget | null>(null);

  const [isApproving, setIsApproving] = useState<boolean>(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  const [isDownloadingClarifications, setIsDownloadingClarifications] =
    useState<boolean>(false);
  const [clarificationsDownloadError, setClarificationsDownloadError] =
    useState<string | null>(null);
  const [exportUrls, setExportUrls] = useState<{
    xlsx: string;
    docx: string;
  } | null>(null);

  const {
    stages,
    events,
    lifecycle,
    revisionLoopCount,
    errorMessage,
    markApprovedLocally,
  } = useRunStream(threadId);

  // Poll /api/health on mount and periodically; auto-load seeded demo when no ?thread= param
  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const res = await fetchHealth();
        if (!active) return;
        setHealth(res);
        setHealthError(false);

        if (!initialResolvedRef.current) {
          initialResolvedRef.current = true;
          if (res.public_demo_mode && res.seeded_demo_thread_id) {
            setThreadId(res.seeded_demo_thread_id);
          } else if (initialStoredThreadRef.current) {
            setThreadId(initialStoredThreadRef.current);
          }
        }
      } catch {
        if (!active) return;
        setHealthError(true);
        if (!initialResolvedRef.current) {
          initialResolvedRef.current = true;
          if (initialStoredThreadRef.current) {
            setThreadId(initialStoredThreadRef.current);
          }
        }
      }
    };
    void check();
    const id = window.setInterval(() => {
      void check();
    }, 15000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, []);

  const refreshRecentThreads = useCallback(async () => {
    try {
      const list = await fetchThreads();
      setRecentThreads(list);
    } catch {
      // ignore non-fatal history load errors
    }
  }, []);

  useEffect(() => {
    void refreshRecentThreads();
  }, [refreshRecentThreads]);

  // Keep sidebar statuses fresh while any run is actively executing
  const hasRunningThread =
    lifecycle === 'running' ||
    recentThreads.some((t) => t.status === 'running');

  useEffect(() => {
    if (!hasRunningThread) return;
    const timer = window.setInterval(() => {
      void refreshRecentThreads();
    }, 3000);
    return () => {
      window.clearInterval(timer);
    };
  }, [hasRunningThread, refreshRecentThreads]);

  useEffect(() => {
    if (!initialResolvedRef.current && threadId === null) return;
    syncThreadInUrl(threadId);
  }, [threadId]);

  const syncDraftsFromState = useCallback(
    (nextState: BidOpsState, preserveDirty: boolean) => {
      setDrafts((prev) => {
        const next: Record<string, LocalRowDraft> = {};
        for (const item of nextState.fit_gap) {
          const reqId = item.citation.req_id;
          const existing = prev[reqId];
          if (preserveDirty && existing && !nextState.human_approved) {
            next[reqId] = existing;
          } else {
            next[reqId] = {
              score: item.score,
              architect_notes: item.architect_notes,
            };
          }
        }
        return next;
      });
    },
    [],
  );

  const loadStateForThread = useCallback(
    async (id: string, preserveDirty = true) => {
      setIsLoadingState(true);
      setStateLoadError(null);
      try {
        const snap = await fetchThreadState(id);
        setBackendStatus(snap.status);
        if (snap.status === 'running' && snap.state.requirements.length === 0) {
          // Brand-new run still decomposing; let SSE stream drive progress until checkpoint lands
          return;
        }
        setBidOpsState(snap.state);
        syncDraftsFromState(snap.state, preserveDirty);
        const haltedNoBid = Boolean(
          snap.state.stop_on_no_bid &&
            snap.state.go_no_go?.decision === 'NO_BID' &&
            !snap.state.human_approved,
        );
        if (
          !haltedNoBid &&
          (snap.state.human_approved || snap.status === 'completed')
        ) {
          setExportUrls({
            xlsx: normalizeExportUrl(id, 'xlsx', snap.state.exports?.xlsx),
            docx: normalizeExportUrl(id, 'docx', snap.state.exports?.docx),
          });
        } else {
          setExportUrls(null);
        }
      } catch (err) {
        setStateLoadError(
          err instanceof Error
            ? err.message
            : 'Failed to load LangGraph checkpoint state.',
        );
      } finally {
        setIsLoadingState(false);
      }
    },
    [syncDraftsFromState],
  );

  // Immediately load checkpointed state when switching/restoring a threadId
  useEffect(() => {
    if (!threadId) return;
    void loadStateForThread(threadId, false);
  }, [threadId, loadStateForThread]);

  // Refresh /api/rfp/state/{id} and sidebar list when SSE stream reaches terminal state
  useEffect(() => {
    if (!threadId) return;
    if (
      lifecycle === 'interrupted' ||
      lifecycle === 'export_ready' ||
      lifecycle === 'halted_no_bid'
    ) {
      void loadStateForThread(threadId, lifecycle === 'interrupted');
      void refreshRecentThreads();
    }
  }, [threadId, lifecycle, loadStateForThread, refreshRecentThreads]);

  const handleToggleSidebarCollapse = useCallback(() => {
    setIsSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(
          SIDEBAR_COLLAPSED_STORAGE_KEY,
          next ? '1' : '0',
        );
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  const handleSelectThread = useCallback(
    (selectedId: string) => {
      initialResolvedRef.current = true;
      if (selectedId === threadId) {
        void loadStateForThread(selectedId, true);
        return;
      }
      setBidOpsState(null);
      setBackendStatus(null);
      setDrafts({});
      setExportUrls(null);
      setApproveError(null);
      setStartError(null);
      setStateLoadError(null);
      setInspectedTarget(null);
      setThreadId(selectedId);
    },
    [threadId, loadStateForThread],
  );

  const resetForNewRun = useCallback(() => {
    initialResolvedRef.current = true;
    syncThreadInUrl(null);
    setThreadId(null);
    setBidOpsState(null);
    setBackendStatus(null);
    setDrafts({});
    setExportUrls(null);
    setApproveError(null);
    setStartError(null);
    setStateLoadError(null);
    setInspectedTarget(null);
    setActiveTab('overview');
  }, []);

  const handleOpenSeededDemo = useCallback(() => {
    const seeded = health?.seeded_demo_thread_id;
    if (!seeded) return;
    handleSelectThread(seeded);
  }, [health?.seeded_demo_thread_id, handleSelectThread]);

  const handleDeleteThread = useCallback(
    async (idToDelete: string) => {
      setDeletingThreadId(idToDelete);
      try {
        await deleteThread(idToDelete);
        await refreshRecentThreads();
        if (threadId === idToDelete) {
          resetForNewRun();
        }
      } catch (err) {
        setStateLoadError(
          err instanceof Error ? err.message : 'Failed to delete saved run.',
        );
      } finally {
        setDeletingThreadId(null);
      }
    },
    [threadId, refreshRecentThreads, resetForNewRun],
  );

  const handleStartSample = useCallback(
    async (clientTerms: string, stopOnNoBid = false) => {
      setIsStartingRun(true);
      setStartError(null);
      setBidOpsState(null);
      setBackendStatus(null);
      setDrafts({});
      setExportUrls(null);
      setApproveError(null);
      setClarificationsDownloadError(null);
      setInspectedTarget(null);
      setActiveTab('overview');

      try {
        const res = await startSampleRun(clientTerms, stopOnNoBid);
        initialResolvedRef.current = true;
        setThreadId(res.thread_id);
        void refreshRecentThreads();
      } catch (err) {
        setStartError(
          err instanceof Error
            ? err.message
            : 'Failed to start sample RFP run.',
        );
      } finally {
        setIsStartingRun(false);
      }
    },
    [refreshRecentThreads],
  );

  const handleUploadFile = useCallback(
    async (file: File, clientTerms: string, stopOnNoBid = false) => {
      setIsStartingRun(true);
      setStartError(null);
      setBidOpsState(null);
      setBackendStatus(null);
      setDrafts({});
      setExportUrls(null);
      setApproveError(null);
      setClarificationsDownloadError(null);
      setInspectedTarget(null);
      setActiveTab('overview');

      try {
        const res = await startFileUploadRun(file, clientTerms, stopOnNoBid);
        initialResolvedRef.current = true;
        setThreadId(res.thread_id);
        void refreshRecentThreads();
      } catch (err) {
        setStartError(
          err instanceof Error ? err.message : 'Failed to upload RFP document.',
        );
      } finally {
        setIsStartingRun(false);
      }
    },
    [refreshRecentThreads],
  );

  const handleChangeScore = useCallback((reqId: string, score: FitScore) => {
    setDrafts((prev) => ({
      ...prev,
      [reqId]: {
        score,
        architect_notes: prev[reqId]?.architect_notes ?? '',
      },
    }));
  }, []);

  const handleChangeNotes = useCallback((reqId: string, notes: string) => {
    setDrafts((prev) => {
      const currentScore = prev[reqId]?.score ?? 'Needs SME';
      return {
        ...prev,
        [reqId]: {
          score: currentScore,
          architect_notes: notes,
        },
      };
    });
  }, []);

  const handleResetEdits = useCallback(() => {
    if (!bidOpsState) return;
    syncDraftsFromState(bidOpsState, false);
  }, [bidOpsState, syncDraftsFromState]);

  const pendingEdits = useMemo<FitGapEdit[]>(() => {
    if (!bidOpsState) return [];
    const edits: FitGapEdit[] = [];
    for (const item of bidOpsState.fit_gap) {
      const reqId = item.citation.req_id;
      const draft = drafts[reqId];
      if (!draft) continue;
      if (
        draft.score !== item.score ||
        draft.architect_notes !== item.architect_notes
      ) {
        edits.push({
          req_id: reqId,
          score: draft.score,
          architect_notes: draft.architect_notes,
        });
      }
    }
    return edits;
  }, [bidOpsState, drafts]);

  const isHaltedNoBid = Boolean(
    bidOpsState?.stop_on_no_bid &&
      bidOpsState?.go_no_go?.decision === 'NO_BID' &&
      !bidOpsState?.human_approved,
  );

  const isApproved =
    !isHaltedNoBid &&
    (Boolean(bidOpsState?.human_approved) ||
      backendStatus === 'completed' ||
      lifecycle === 'export_ready' ||
      exportUrls !== null);

  const handleDownloadClarifications = useCallback(async () => {
    if (!threadId) return;
    setIsDownloadingClarifications(true);
    setClarificationsDownloadError(null);
    try {
      await downloadClarifications(threadId);
    } catch (err) {
      setClarificationsDownloadError(
        err instanceof Error
          ? err.message
          : 'Failed to download pre-bid clarifications workbook.',
      );
    } finally {
      setIsDownloadingClarifications(false);
    }
  }, [threadId]);

  const handleApproveAndExport = useCallback(async () => {
    if (!threadId || isApproved) return;
    setIsApproving(true);
    setApproveError(null);
    try {
      const res = await approveAndExport(threadId, {
        fit_gap: pendingEdits,
        approver: 'lead_architect',
      });
      const resolvedId = res.thread_id || threadId;
      const xlsxUrl = normalizeExportUrl(
        resolvedId,
        'xlsx',
        res.exports?.xlsx,
      );
      const docxUrl = normalizeExportUrl(
        resolvedId,
        'docx',
        res.exports?.docx,
      );

      if (resolvedId !== threadId) {
        setThreadId(resolvedId);
      }
      setExportUrls({ xlsx: xlsxUrl, docx: docxUrl });
      markApprovedLocally();
      await loadStateForThread(resolvedId, false);
      void refreshRecentThreads();

      // Auto-trigger both downloads with a short stagger so browsers permit both streams
      triggerFileDownload(xlsxUrl, `rtm-${resolvedId.slice(0, 8)}.xlsx`);
      window.setTimeout(() => {
        triggerFileDownload(
          docxUrl,
          `proposal-brief-${resolvedId.slice(0, 8)}.docx`,
        );
      }, 350);
    } catch (err) {
      setApproveError(
        err instanceof Error
          ? err.message
          : 'Failed to approve Fit-Gap matrix and generate exports.',
      );
    } finally {
      setIsApproving(false);
    }
  }, [
    threadId,
    isApproved,
    pendingEdits,
    markApprovedLocally,
    loadStateForThread,
    refreshRecentThreads,
  ]);

  const handleInspectPlainCitation = useCallback((citation: Citation) => {
    setInspectedTarget({ citation });
  }, []);

  const kpis = useMemo(() => {
    if (!bidOpsState) return null;
    const mandatoryCount = bidOpsState.requirements.filter(
      (r) => r.mandatory,
    ).length;
    let readyCount = 0;
    let customOrSmeCount = 0;
    for (const fg of bidOpsState.fit_gap) {
      const sc = drafts[fg.citation.req_id]?.score ?? fg.score;
      if (sc === 'Out-of-Box' || sc === 'Config') readyCount += 1;
      else customOrSmeCount += 1;
    }
    const criticalHighRisks = bidOpsState.risks.filter(
      (r) => r.severity === 'Critical' || r.severity === 'High',
    ).length;

      const totalRedactions = Object.values(
        bidOpsState.redaction_counts ?? {},
      ).reduce((acc, n) => acc + n, 0);
      const totalTokens =
        (bidOpsState.token_usage?.prompt_tokens ?? 0) +
        (bidOpsState.token_usage?.completion_tokens ?? 0);
      const estimatedUsd = bidOpsState.token_usage?.estimated_usd ?? 0;

    return {
      totalReqs: bidOpsState.requirements.length,
      mandatoryCount,
      readyCount,
      customOrSmeCount,
      storyPoints: bidOpsState.safe_plan?.total_story_points ?? 0,
      sprints: bidOpsState.safe_plan?.estimated_sprints ?? 0,
      criticalHighRisks,
      totalRisks: bidOpsState.risks.length,
      traceabilityClean: bidOpsState.traceability_flags.length === 0,
      totalRedactions,
      redactionEntries: Object.entries(bidOpsState.redaction_counts ?? {}),
      totalTokens,
      estimatedUsd,
    };
  }, [bidOpsState, drafts]);

  const inspectedDraft = inspectedTarget
    ? drafts[inspectedTarget.citation.req_id]
    : undefined;

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <Header
        health={health}
        healthError={healthError}
        activeRfpName={bidOpsState?.rfp_name ?? null}
        threadId={threadId}
        threadCount={recentThreads.length}
        onToggleMobileSidebar={() => setIsMobileSidebarOpen((o) => !o)}
        onOpenSeededDemo={handleOpenSeededDemo}
        onResetRun={resetForNewRun}
      />

      <div className="flex flex-1">
        <ThreadHistorySidebar
          threads={recentThreads}
          activeThreadId={threadId}
          publicDemoMode={Boolean(health?.public_demo_mode)}
          isCollapsed={isSidebarCollapsed}
          isMobileOpen={isMobileSidebarOpen}
          deletingThreadId={deletingThreadId}
          onToggleCollapse={handleToggleSidebarCollapse}
          onCloseMobile={() => setIsMobileSidebarOpen(false)}
          onSelectThread={handleSelectThread}
          onNewRun={resetForNewRun}
          onDeleteThread={(id) => void handleDeleteThread(id)}
        />

        <main className="min-w-0 flex-1 space-y-6 px-4 py-6 sm:px-6">
          <div className="mx-auto w-full max-w-[1440px] space-y-6">
        <UploadPanel
          onStartSample={handleStartSample}
          onUploadFile={handleUploadFile}
          isSubmitting={isStartingRun}
          hasActiveRun={Boolean(threadId)}
          error={startError}
        />

        {threadId && (
          <PipelineTracker
            stages={stages}
            events={events}
            lifecycle={lifecycle}
            revisionLoopCount={revisionLoopCount}
            stateRevisionCount={bidOpsState?.revision_count}
            backendStatus={backendStatus}
            isHaltedNoBid={isHaltedNoBid}
            errorMessage={errorMessage}
          />
        )}

        {isLoadingState && !bidOpsState && (
          <div className="flex items-center justify-center gap-3 rounded-xl border border-slate-200 bg-white p-8 text-sm font-medium text-slate-600 shadow-2xs">
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
            <span>Loading checkpointed Fit-Gap matrix &amp; SAFe plan...</span>
          </div>
        )}

        {stateLoadError && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-5 py-3.5 text-xs font-medium text-rose-900">
            <span>
              <strong>Failed to load run state:</strong> {stateLoadError}
            </span>
            {threadId && (
              <button
                type="button"
                onClick={() => void loadStateForThread(threadId, true)}
                className="rounded-md border border-rose-300 bg-white px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100"
              >
                Retry
              </button>
            )}
          </div>
        )}

        {bidOpsState && kpis && (
          <div className="space-y-6 pb-8">
            {bidOpsState.ingestion_warnings &&
              bidOpsState.ingestion_warnings.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-5 py-3.5 text-xs text-amber-900">
                  <div className="font-bold">Ingestion / OCR Warnings</div>
                  <ul className="mt-1 list-disc space-y-0.5 pl-5">
                    {bidOpsState.ingestion_warnings.map((w, idx) => (
                      <li key={idx}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

            {/* Executive KPI Summary Strip */}
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Decomposed Scope
                </div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="font-mono text-2xl font-bold text-slate-900">
                    {kpis.totalReqs}
                  </span>
                  <span className="text-xs text-slate-500">
                    Requirements ({kpis.mandatoryCount} Mandatory)
                  </span>
                </div>
                {kpis.totalRedactions > 0 && (
                  <div
                    data-testid="pii-redaction-pill"
                    className="mt-1.5 inline-flex flex-wrap items-center gap-1 rounded bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 ring-1 ring-emerald-200"
                    title={kpis.redactionEntries
                      .map(([k, v]) => `${k}: ${v}`)
                      .join(', ')}
                  >
                    <span>{kpis.totalRedactions} PII/pricing items scrubbed</span>
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  COTS Fit vs Custom/SME
                </div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="font-mono text-2xl font-bold text-emerald-700">
                    {kpis.readyCount}
                  </span>
                  <span className="text-xs text-slate-500">
                    OOB/Config &middot; {kpis.customOrSmeCount} Build/SME
                  </span>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  SAFe Delivery Sizing
                </div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="font-mono text-2xl font-bold text-indigo-700">
                    {kpis.storyPoints} SP
                  </span>
                  <span className="text-xs text-slate-500">
                    across {kpis.sprints} Sprints
                  </span>
                </div>
                {kpis.totalTokens > 0 && (
                  <div
                    data-testid="token-telemetry-pill"
                    className="mt-1.5 inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-700"
                  >
                    <span>
                      {kpis.totalTokens.toLocaleString()} tok &middot; $
                      {kpis.estimatedUsd.toFixed(4)}
                    </span>
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Red-Team &amp; Traceability
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="font-mono text-2xl font-bold text-slate-900">
                    {kpis.totalRisks}
                  </span>
                  <span className="text-xs text-slate-500">
                    Risks ({kpis.criticalHighRisks} Crit/High)
                  </span>
                  {kpis.traceabilityClean && (
                    <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-200">
                      100% Grounded
                    </span>
                  )}
                </div>
              </div>
            </div>

            {/* Go / No-Go Executive Qualification Scorecard */}
            {bidOpsState.go_no_go && (
              <GoNoGoCard
                assessment={bidOpsState.go_no_go}
                requirements={bidOpsState.requirements}
                clarificationCount={
                  bidOpsState.clarification_questions?.length ?? 0
                }
                blockerQuestionCount={
                  (bidOpsState.clarification_questions ?? []).filter(
                    (q) => q.priority === 'Blocker',
                  ).length
                }
                isDownloadingClarifications={isDownloadingClarifications}
                onDownloadClarifications={() =>
                  void handleDownloadClarifications()
                }
                onOpenClarificationsTab={() => setActiveTab('clarifications')}
                onInspectCitation={handleInspectPlainCitation}
              />
            )}

            {/* Section View Switcher (Default: All / Overview) */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-2">
              <nav
                className="flex flex-wrap items-center gap-1.5"
                aria-label="Workbench sections"
              >
                {(
                  [
                    { id: 'overview', label: 'All / Overview' },
                    {
                      id: 'fitgap',
                      label: `Fit-Gap Matrix (${bidOpsState.fit_gap.length})`,
                    },
                    {
                      id: 'clarifications',
                      label: `Pre-Bid Q&A (${bidOpsState.clarification_questions?.length ?? 0})`,
                    },
                    {
                      id: 'architecture',
                      label: `Architecture & SAFe PI (${bidOpsState.safe_plan?.epics.length ?? 0} Epics)`,
                    },
                    {
                      id: 'risks',
                      label: `Red-Team Risks (${bidOpsState.risks.length})`,
                    },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    data-testid={`tab-${tab.id}`}
                    onClick={() => setActiveTab(tab.id)}
                    className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
                      activeTab === tab.id
                        ? 'bg-slate-900 text-white shadow-2xs'
                        : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100 hover:text-slate-900'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </nav>

              <span className="text-xs text-slate-500">
                Click any <code className="font-mono text-indigo-700">REQ-ID &middot; p.N</code> pill to inspect source RFP &amp; KB chunks
              </span>
            </div>

            {/* Fit-Gap Matrix */}
            {(activeTab === 'overview' || activeTab === 'fitgap') && (
              <FitGapTable
                state={bidOpsState}
                drafts={drafts}
                pendingEditCount={pendingEdits.length}
                isApproved={isApproved}
                onChangeScore={handleChangeScore}
                onChangeNotes={handleChangeNotes}
                onResetEdits={handleResetEdits}
                onInspectCitation={setInspectedTarget}
              />
            )}

            {/* Pre-Bid Clarification Questions Panel */}
            {(activeTab === 'overview' || activeTab === 'clarifications') &&
              (bidOpsState.clarification_questions?.length ?? 0) > 0 && (
                <ClarificationsPanel
                  questions={bidOpsState.clarification_questions ?? []}
                  isDownloading={isDownloadingClarifications}
                  downloadError={clarificationsDownloadError}
                  onDownload={() => void handleDownloadClarifications()}
                  onInspectCitation={handleInspectPlainCitation}
                />
              )}

            {/* Architecture + SAFe PI Backlog */}
            {(activeTab === 'overview' || activeTab === 'architecture') &&
              bidOpsState.safe_plan && (
                <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
                  <div className="xl:col-span-6">
                    <ArchitecturePreview
                      mermaidCode={bidOpsState.safe_plan.mermaid}
                    />
                  </div>
                  <div className="xl:col-span-6">
                    <PiBacklog
                      safePlan={bidOpsState.safe_plan}
                      onInspectCitation={handleInspectPlainCitation}
                    />
                  </div>
                </div>
              )}

            {/* Red-Team Risk Register */}
            {(activeTab === 'overview' || activeTab === 'risks') && (
              <RiskRegister
                risks={bidOpsState.risks}
                revisionCount={bidOpsState.revision_count}
                maxRevisions={bidOpsState.max_revisions}
                onInspectCitation={handleInspectPlainCitation}
              />
            )}
          </div>
        )}
          </div>
        </main>
      </div>

      {/* Sticky HITL Approval & Export Bar */}
      {threadId && bidOpsState && !isHaltedNoBid && (
        <ApproveBar
          threadId={threadId}
          pendingEditCount={pendingEdits.length}
          isApproving={isApproving}
          isApproved={isApproved}
          approverName={bidOpsState.approver}
          xlsxUrl={exportUrls?.xlsx}
          docxUrl={exportUrls?.docx}
          approveError={approveError}
          onApprove={handleApproveAndExport}
        />
      )}

      {/* Citation & Grounded KB Evidence Side Drawer */}
      <CitationDrawer
        target={inspectedTarget}
        state={bidOpsState}
        effectiveScore={inspectedDraft?.score}
        effectiveNotes={inspectedDraft?.architect_notes}
        onClose={() => setInspectedTarget(null)}
      />
    </div>
  );
};

export default App;
