import type {
  ApprovalPayload,
  ApproveResponse,
  BidOpsState,
  HealthResponse,
  RunResponse,
  StateResponse,
  ThreadRunStatus,
  ThreadSummary,
} from './types';

async function parseError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown; message?: unknown };
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail)) {
      return body.detail
        .map((item) =>
          typeof item === 'object' && item !== null && 'msg' in item
            ? String((item as { msg: unknown }).msg)
            : JSON.stringify(item),
        )
        .join('; ');
    }
    if (typeof body.message === 'string') return body.message;
  } catch {
    // fall through to statusText
  }
  return `${res.status} ${res.statusText || 'Request failed'}`;
}

export function parseClientTerms(raw: string): string[] {
  return raw
    .split(',')
    .map((t) => t.trim())
    .filter((t) => t.length > 0);
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch('/api/health', {
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return (await res.json()) as HealthResponse;
}

export async function fetchRecentThreads(): Promise<ThreadSummary[]> {
  const res = await fetch('/api/rfp/threads', {
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  const data = (await res.json()) as { threads?: ThreadSummary[] };
  return Array.isArray(data.threads) ? data.threads : [];
}

export async function startSampleRun(
  clientTermsRaw: string,
): Promise<RunResponse> {
  const terms = parseClientTerms(clientTermsRaw);
  const payload: { sample: true; client_terms?: string[] } = { sample: true };
  if (terms.length > 0) {
    payload.client_terms = terms;
  }
  const res = await fetch('/api/rfp/run', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return (await res.json()) as RunResponse;
}

export async function startFileUploadRun(
  file: File,
  clientTermsRaw: string,
): Promise<RunResponse> {
  const form = new FormData();
  form.append('file', file);
  const trimmedTerms = parseClientTerms(clientTermsRaw).join(', ');
  if (trimmedTerms.length > 0) {
    form.append('client_terms', trimmedTerms);
  }
  const res = await fetch('/api/rfp/run', {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return (await res.json()) as RunResponse;
}

export async function fetchThreadState(
  threadId: string,
): Promise<StateResponse> {
  const res = await fetch(
    `/api/rfp/state/${encodeURIComponent(threadId)}`,
    {
      headers: { Accept: 'application/json' },
    },
  );
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  const data = (await res.json()) as StateResponse | BidOpsState;
  if ('state' in data && data.state && typeof data.state === 'object') {
    return data;
  }
  // Defensive fallback if an endpoint returns bare BidOpsState
  const bareState = data as BidOpsState;
  const derivedStatus: ThreadRunStatus = bareState.human_approved
    ? 'completed'
    : 'awaiting_approval';
  return {
    state: bareState,
    next: [],
    status: derivedStatus,
  };
}

export async function approveAndExport(
  threadId: string,
  payload: ApprovalPayload,
): Promise<ApproveResponse> {
  const res = await fetch(
    `/api/rfp/approve/${encodeURIComponent(threadId)}`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return (await res.json()) as ApproveResponse;
}

export function getExportUrl(
  threadId: string,
  format: 'xlsx' | 'docx',
): string {
  return `/api/rfp/export/${encodeURIComponent(threadId)}/${format}`;
}

export function formatPageRef(pageRef: string): string {
  const trimmed = pageRef.trim();
  const stripped = trimmed.replace(/^p(?:age)?\.?\s*/i, '');
  return `p.${stripped || trimmed}`;
}

export function formatElapsed(ms: number | null): string {
  if (ms === null || Number.isNaN(ms)) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}
