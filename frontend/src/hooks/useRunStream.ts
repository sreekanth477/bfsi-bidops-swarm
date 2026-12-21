import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchThreadState } from '../api';
import {
  PIPELINE_STAGES,
  type PipelineNodeName,
  type StepEvent,
} from '../types';

export type StageVisualStatus = 'pending' | 'running' | 'completed' | 'error';

export type WorkflowLifecycle =
  | 'idle'
  | 'running'
  | 'interrupted'
  | 'export_ready'
  | 'halted_no_bid'
  | 'error';

export interface StageState {
  node: PipelineNodeName;
  status: StageVisualStatus;
  elapsedMs: number | null;
  summary: Record<string, unknown>;
  startedCount: number;
  completedCount: number;
}

export interface RunStreamResult {
  stages: Record<PipelineNodeName, StageState>;
  events: StepEvent[];
  lifecycle: WorkflowLifecycle;
  revisionLoopCount: number;
  errorMessage: string | null;
  markApprovedLocally: () => void;
}

function createInitialStages(): Record<PipelineNodeName, StageState> {
  return {
    rfp_decomposer: {
      node: 'rfp_decomposer',
      status: 'pending',
      elapsedMs: null,
      summary: {},
      startedCount: 0,
      completedCount: 0,
    },
    bid_qualifier: {
      node: 'bid_qualifier',
      status: 'pending',
      elapsedMs: null,
      summary: {},
      startedCount: 0,
      completedCount: 0,
    },
    fit_gap_agent: {
      node: 'fit_gap_agent',
      status: 'pending',
      elapsedMs: null,
      summary: {},
      startedCount: 0,
      completedCount: 0,
    },
    safe_architect: {
      node: 'safe_architect',
      status: 'pending',
      elapsedMs: null,
      summary: {},
      startedCount: 0,
      completedCount: 0,
    },
    red_team_reviewer: {
      node: 'red_team_reviewer',
      status: 'pending',
      elapsedMs: null,
      summary: {},
      startedCount: 0,
      completedCount: 0,
    },
  };
}

function isPipelineStage(node: string): node is PipelineNodeName {
  return (PIPELINE_STAGES as readonly string[]).includes(node);
}

export function useRunStream(threadId: string | null): RunStreamResult {
  const [stages, setStages] =
    useState<Record<PipelineNodeName, StageState>>(createInitialStages);
  const [events, setEvents] = useState<StepEvent[]>([]);
  const [lifecycle, setLifecycle] = useState<WorkflowLifecycle>('idle');
  const [revisionLoopCount, setRevisionLoopCount] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const terminalReachedRef = useRef<boolean>(false);
  const redTeamCompletedCountRef = useRef<number>(0);
  const handledEventsRef = useRef<WeakSet<Event>>(new WeakSet());

  const markApprovedLocally = useCallback(() => {
    terminalReachedRef.current = true;
    setLifecycle('export_ready');
  }, []);

  useEffect(() => {
    if (!threadId) {
      setStages(createInitialStages());
      setEvents([]);
      setLifecycle('idle');
      setRevisionLoopCount(0);
      setErrorMessage(null);
      terminalReachedRef.current = false;
      redTeamCompletedCountRef.current = 0;
      handledEventsRef.current = new WeakSet();
      return;
    }

    setStages(createInitialStages());
    setEvents([]);
    setLifecycle('running');
    setRevisionLoopCount(0);
    setErrorMessage(null);
    terminalReachedRef.current = false;
    redTeamCompletedCountRef.current = 0;
    handledEventsRef.current = new WeakSet();

    let cancelled = false;
    let pollTimer: number | null = null;

    const es = new EventSource(
      `/api/rfp/stream/${encodeURIComponent(threadId)}`,
    );

    const stopPolling = () => {
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const startFallbackPolling = () => {
      if (pollTimer !== null || terminalReachedRef.current || cancelled) return;
      let attempts = 0;
      const pollOnce = async () => {
        if (cancelled || terminalReachedRef.current) {
          stopPolling();
          return;
        }
        attempts += 1;
        try {
          const snap = await fetchThreadState(threadId);
          if (cancelled) return;

          if (snap.state.revision_count > 1) {
            setRevisionLoopCount((prev) =>
              Math.max(prev, snap.state.revision_count - 1),
            );
          }

          if (
            snap.status === 'awaiting_approval' ||
            snap.status === 'completed'
          ) {
            terminalReachedRef.current = true;
            stopPolling();
            es.close();
            const haltedEarly = Boolean(
              snap.status === 'completed' &&
                snap.state.stop_on_no_bid &&
                snap.state.go_no_go?.decision === 'NO_BID' &&
                !snap.state.human_approved,
            );
            setStages((prev) => {
              const updated = { ...prev };
              for (const stageName of PIPELINE_STAGES) {
                const cur = updated[stageName];
                if (
                  haltedEarly &&
                  stageName !== 'rfp_decomposer' &&
                  stageName !== 'bid_qualifier'
                ) {
                  updated[stageName] = {
                    ...cur,
                    status: 'pending',
                  };
                } else {
                  updated[stageName] = {
                    ...cur,
                    status: 'completed',
                  };
                }
              }
              return updated;
            });
            // In MockLLM & revision workflows, revision_count == 2 after 1 revision loop (2 passes of Red-Team)
            if (snap.state.revision_count >= 2) {
              setRevisionLoopCount(1);
            }
            setLifecycle(
              haltedEarly
                ? 'halted_no_bid'
                : snap.status === 'completed'
                  ? 'export_ready'
                  : 'interrupted',
            );
          } else if (snap.status === 'error') {
            terminalReachedRef.current = true;
            stopPolling();
            es.close();
            setLifecycle('error');
            setErrorMessage('Pipeline reported an error state.');
          } else if (attempts >= 45) {
            stopPolling();
          }
        } catch {
          if (attempts >= 45) {
            stopPolling();
          }
        }
      };
      void pollOnce();
      pollTimer = window.setInterval(() => {
        void pollOnce();
      }, 1500);
    };

    const handleRawEvent = (msg: MessageEvent<string>) => {
      if (cancelled || !msg.data) return;
      if (handledEventsRef.current.has(msg)) return;
      handledEventsRef.current.add(msg);

      let parsed: StepEvent;
      try {
        parsed = JSON.parse(msg.data) as StepEvent;
      } catch {
        return;
      }
      if (!parsed || typeof parsed.node !== 'string') return;

      setEvents((prev) => [...prev, parsed]);

      if (isPipelineStage(parsed.node)) {
        const nodeName = parsed.node;

        if (
          nodeName === 'red_team_reviewer' &&
          parsed.status === 'completed'
        ) {
          redTeamCompletedCountRef.current += 1;
        }

        if (nodeName === 'safe_architect') {
          const revFromSummary =
            typeof parsed.summary?.revision === 'number'
              ? parsed.summary.revision
              : 0;
          if (revFromSummary >= 1 || redTeamCompletedCountRef.current >= 1) {
            setRevisionLoopCount(1);
          }
        }

        setStages((prev) => {
          const cur = prev[nodeName];
          const nextStarted =
            parsed.status === 'started'
              ? cur.startedCount + 1
              : cur.startedCount;
          const nextCompleted =
            parsed.status === 'completed'
              ? cur.completedCount + 1
              : cur.completedCount;

          if (
            nodeName === 'safe_architect' &&
            (nextStarted >= 2 || nextCompleted >= 2)
          ) {
            setRevisionLoopCount(1);
          }

          let nextStatus: StageVisualStatus = cur.status;
          if (parsed.status === 'started') {
            nextStatus = 'running';
          } else if (
            parsed.status === 'completed' ||
            parsed.status === 'halted_no_bid'
          ) {
            nextStatus = 'completed';
          } else if (parsed.status === 'error') {
            nextStatus = 'error';
          }

          const mergedSummary =
            parsed.summary && Object.keys(parsed.summary).length > 0
              ? parsed.summary
              : cur.summary;

          return {
            ...prev,
            [nodeName]: {
              ...cur,
              status: nextStatus,
              elapsedMs:
                parsed.status === 'completed' || parsed.elapsed_ms > 0
                  ? parsed.elapsed_ms
                  : cur.elapsedMs,
              summary: mergedSummary,
              startedCount: nextStarted,
              completedCount: nextCompleted,
            },
          };
        });
      }

      if (parsed.status === 'interrupted') {
        terminalReachedRef.current = true;
        stopPolling();
        es.close();
        setLifecycle('interrupted');
      } else if (parsed.status === 'export_ready') {
        terminalReachedRef.current = true;
        stopPolling();
        es.close();
        setLifecycle('export_ready');
      } else if (parsed.status === 'halted_no_bid') {
        terminalReachedRef.current = true;
        stopPolling();
        es.close();
        setLifecycle('halted_no_bid');
      } else if (parsed.status === 'error') {
        terminalReachedRef.current = true;
        stopPolling();
        es.close();
        const detail =
          typeof parsed.summary?.error === 'string'
            ? parsed.summary.error
            : typeof parsed.summary?.message === 'string'
              ? parsed.summary.message
              : `Pipeline error in ${parsed.node}`;
        setErrorMessage(detail);
        setLifecycle('error');
      }
    };

    es.addEventListener('step', handleRawEvent as EventListener);
    es.onmessage = handleRawEvent;

    es.onerror = () => {
      if (cancelled || terminalReachedRef.current) {
        es.close();
        return;
      }
      // Stream closed or encountered transient disconnect before terminal event:
      // close EventSource to prevent duplicate replay loops and poll /api/rfp/state/{id}.
      es.close();
      startFallbackPolling();
    };

    return () => {
      cancelled = true;
      stopPolling();
      es.close();
    };
  }, [threadId]);

  return {
    stages,
    events,
    lifecycle,
    revisionLoopCount,
    errorMessage,
    markApprovedLocally,
  };
}
