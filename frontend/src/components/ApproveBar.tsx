import React from 'react';
import { getExportUrl } from '../api';

interface ApproveBarProps {
  threadId: string;
  pendingEditCount: number;
  isApproving: boolean;
  isApproved: boolean;
  approverName?: string | null;
  xlsxUrl?: string | null;
  docxUrl?: string | null;
  approveError: string | null;
  onApprove: () => Promise<void>;
}

export const ApproveBar: React.FC<ApproveBarProps> = ({
  threadId,
  pendingEditCount,
  isApproving,
  isApproved,
  approverName,
  xlsxUrl,
  docxUrl,
  approveError,
  onApprove,
}) => {
  const resolvedXlsxUrl = xlsxUrl || getExportUrl(threadId, 'xlsx');
  const resolvedDocxUrl = docxUrl || getExportUrl(threadId, 'docx');

  return (
    <div className="sticky bottom-0 z-30 border-t border-slate-200 bg-white/95 shadow-[0_-4px_20px_rgba(15,23,42,0.08)] backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-2 px-4 py-3.5 sm:px-6">
        {approveError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-900">
            <strong>Approval Failed:</strong> {approveError}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`inline-flex h-2.5 w-2.5 rounded-full ${
                isApproved ? 'bg-emerald-500' : 'bg-amber-500 animate-pulse'
              }`}
            />
            <div>
              <div className="flex flex-wrap items-center gap-2 text-sm font-bold text-slate-900">
                <span>
                  {isApproved
                    ? 'Architect Sign-Off Complete — Deliverables Exported'
                    : 'Human-in-the-Loop Gate (Guardrail #4)'}
                </span>
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-600">
                  approver: {approverName || 'lead_architect'}
                </span>
              </div>
              <p className="text-xs text-slate-500">
                {isApproved
                  ? 'RTM (.xlsx) and Executive Proposal Brief (.docx) reflect the human-approved Fit-Gap matrix.'
                  : pendingEditCount > 0
                    ? `${pendingEditCount} modified Fit-Gap ${pendingEditCount === 1 ? 'row' : 'rows'} will be committed to the LangGraph checkpoint upon approval.`
                    : 'Review Fit-Gap scores and notes above, then click Approve & Export to resume the LangGraph workflow.'}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {isApproved && (
              <>
                <a
                  href={resolvedXlsxUrl}
                  download
                  data-testid="export-link-xlsx"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-900 shadow-2xs transition hover:bg-emerald-100"
                >
                  <svg
                    className="h-4 w-4 text-emerald-700"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={2}
                  >
                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                    <polyline points="7 10 12 15 17 10" />
                    <line x1="12" y1="15" x2="12" y2="3" />
                  </svg>
                  <span>Download RTM (.xlsx)</span>
                </a>

                <a
                  href={resolvedDocxUrl}
                  download
                  data-testid="export-link-docx"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-900 shadow-2xs transition hover:bg-indigo-100"
                >
                  <svg
                    className="h-4 w-4 text-indigo-700"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={2}
                  >
                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                    <polyline points="7 10 12 15 17 10" />
                    <line x1="12" y1="15" x2="12" y2="3" />
                  </svg>
                  <span>Download Brief (.docx)</span>
                </a>
              </>
            )}

            <button
              type="button"
              data-testid="approve-export-btn"
              disabled={isApproving || isApproved}
              onClick={() => void onApprove()}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2.5 text-xs font-bold shadow-xs transition focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 sm:text-sm ${
                isApproved
                  ? 'cursor-default border border-emerald-300 bg-emerald-600 text-white opacity-90'
                  : 'bg-indigo-600 text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60'
              }`}
            >
              {isApproving ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  <span>Approving &amp; Generating Exports...</span>
                </>
              ) : isApproved ? (
                <>
                  <span>&#10003; Approved &amp; Exported</span>
                </>
              ) : (
                <>
                  <span>Approve &amp; Export (.xlsx + .docx)</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
