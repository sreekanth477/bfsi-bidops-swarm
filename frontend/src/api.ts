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

const DEMO_SESSION_STORAGE_KEY = 'bidops_demo_session';

export function getDemoSessionId(): string {
  try {
    const existing = window.localStorage.getItem(DEMO_SESSION_STORAGE_KEY);
    if (existing && /^[A-Za-z0-9_-]{8,64}$/.test(existing)) {
      return existing;
    }
    const bytes = new Uint8Array(8);
    window.crypto.getRandomValues(bytes);
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join(
      '',
    );
    const generated = `sess-${hex}`;
    window.localStorage.setItem(DEMO_SESSION_STORAGE_KEY, generated);
    return generated;
  } catch {
    return 'sess-ephemeral';
  }
}

function withSessionHeaders(
  headers: Record<string, string> = {},
): Record<string, string> {
  return {
    'X-Demo-Session': getDemoSessionId(),
    ...headers,
  };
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

export async function fetchThreads(): Promise<ThreadSummary[]> {
  const res = await fetch('/api/rfp/threads', {
    headers: withSessionHeaders({ Accept: 'application/json' }),
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  const data = (await res.json()) as { threads?: ThreadSummary[] };
  return Array.isArray(data.threads) ? data.threads : [];
}

export const fetchRecentThreads = fetchThreads;

export async function deleteThread(
  threadId: string,
): Promise<{ deleted: string }> {
  const res = await fetch(
    `/api/rfp/threads/${encodeURIComponent(threadId)}`,
    {
      method: 'DELETE',
      headers: withSessionHeaders({ Accept: 'application/json' }),
    },
  );
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return (await res.json()) as { deleted: string };
}

export async function startSampleRun(
  clientTermsRaw: string,
  stopOnNoBid = false,
): Promise<RunResponse> {
  const terms = parseClientTerms(clientTermsRaw);
  const payload: {
    sample: true;
    client_terms?: string[];
    stop_on_no_bid?: boolean;
  } = { sample: true };
  if (terms.length > 0) {
    payload.client_terms = terms;
  }
  if (stopOnNoBid) {
    payload.stop_on_no_bid = true;
  }
  const res = await fetch('/api/rfp/run', {
    method: 'POST',
    headers: withSessionHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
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
  stopOnNoBid = false,
): Promise<RunResponse> {
  const form = new FormData();
  form.append('file', file);
  const trimmedTerms = parseClientTerms(clientTermsRaw).join(', ');
  if (trimmedTerms.length > 0) {
    form.append('client_terms', trimmedTerms);
  }
  if (stopOnNoBid) {
    form.append('stop_on_no_bid', 'true');
  }
  const res = await fetch('/api/rfp/run', {
    method: 'POST',
    headers: withSessionHeaders({ Accept: 'application/json' }),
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
      headers: withSessionHeaders({
        'Content-Type': 'application/json',
        Accept: 'application/json',
      }),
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
  format: 'xlsx' | 'docx' | 'clarifications',
): string {
  return `/api/rfp/export/${encodeURIComponent(threadId)}/${format}`;
}

export async function downloadClarifications(threadId: string): Promise<void> {
  const url = getExportUrl(threadId, 'clarifications');
  const res = await fetch(url, {
    headers: withSessionHeaders({
      Accept:
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  const blob = await res.blob();
  const cd = res.headers.get('content-disposition') ?? '';
  const match = /filename="?([^";]+)"?/i.exec(cd);
  const filename =
    match?.[1]?.trim() || `prebid_clarifications_${threadId.slice(0, 12)}.xlsx`;

  const objUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objUrl;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objUrl), 1500);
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

export function formatRelativeTime(isoTimestamp: string): string {
  if (!isoTimestamp) return 'just now';
  const parsed = Date.parse(isoTimestamp);
  if (Number.isNaN(parsed)) return 'just now';
  const diffSec = Math.max(0, Math.floor((Date.now() - parsed) / 1000));
  if (diffSec < 45) return 'just now';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  return new Date(parsed).toLocaleDateString();
}
