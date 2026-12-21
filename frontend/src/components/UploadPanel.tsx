import React, { useRef, useState } from 'react';

interface UploadPanelProps {
  onStartSample: (clientTerms: string, stopOnNoBid: boolean) => Promise<void>;
  onUploadFile: (
    file: File,
    clientTerms: string,
    stopOnNoBid: boolean,
  ) => Promise<void>;
  isSubmitting: boolean;
  hasActiveRun: boolean;
  error: string | null;
}

const ACCEPTED_EXTENSIONS = ['.pdf', '.docx', '.md'];

export const UploadPanel: React.FC<UploadPanelProps> = ({
  onStartSample,
  onUploadFile,
  isSubmitting,
  hasActiveRun,
  error,
}) => {
  const [clientTerms, setClientTerms] = useState<string>('');
  const [stopOnNoBid, setStopOnNoBid] = useState<boolean>(false);
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [selectedFileName, setSelectedFileName] = useState<string | null>(null);
  const [expandedWhenActive, setExpandedWhenActive] = useState<boolean>(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const validateAndSubmitFile = async (file: File) => {
    setLocalError(null);
    const lower = file.name.toLowerCase();
    const valid = ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext));
    if (!valid) {
      setLocalError(
        `Unsupported file format "${file.name}". Upload a .pdf, .docx, or .md RFP document.`,
      );
      return;
    }
    setSelectedFileName(file.name);
    await onUploadFile(file, clientTerms, stopOnNoBid);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isSubmitting) return;
    const droppedFile = e.dataTransfer.files?.[0];
    if (droppedFile) {
      void validateAndSubmitFile(droppedFile);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      void validateAndSubmitFile(file);
    }
    e.target.value = '';
  };

  const displayError = localError ?? error;

  if (hasActiveRun && !expandedWhenActive) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-5 py-3.5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-1 font-semibold text-emerald-800 ring-1 ring-emerald-200">
              PII Pre-Processor Active
            </span>
            <span>
              Account numbers, IFSC, PAN, Aadhaar, contacts &amp; pricing tables
              scrubbed before LLM routing.
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="load-sample-btn"
              disabled={isSubmitting}
              onClick={() => void onStartSample(clientTerms, stopOnNoBid)}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50"
            >
              {isSubmitting
                ? 'Starting Swarm...'
                : 'Load Sample Trade Finance RFP'}
            </button>
            <button
              type="button"
              onClick={() => setExpandedWhenActive(true)}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              Upload Custom RFP
            </button>
          </div>
        </div>
        {displayError && (
          <div className="mt-2.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            {displayError}
          </div>
        )}
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            Ingest Banking RFP &amp; Launch BidOps Swarm
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 sm:text-sm">
            Docling structural table/section parser + deterministic PII masking
            pre-processor (Guardrail #3).
          </p>
        </div>
        {hasActiveRun && (
          <button
            type="button"
            onClick={() => setExpandedWhenActive(false)}
            className="text-xs font-medium text-slate-500 hover:text-slate-800"
          >
            Collapse Panel
          </button>
        )}
      </div>

      <div className="mt-5 grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Drag-and-drop Dropzone */}
        <div className="lg:col-span-7">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              if (!isSubmitting) setIsDragging(true);
            }}
            onDragLeave={(e) => {
              e.preventDefault();
              setIsDragging(false);
            }}
            onDrop={handleDrop}
            onClick={() => {
              if (!isSubmitting) fileInputRef.current?.click();
            }}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if ((e.key === 'Enter' || e.key === ' ') && !isSubmitting) {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={`flex min-h-[168px] cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition ${
              isDragging
                ? 'border-indigo-500 bg-indigo-50/70'
                : 'border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-slate-50'
            } ${isSubmitting ? 'pointer-events-none opacity-60' : ''}`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.md"
              onChange={handleFileChange}
              className="hidden"
              aria-label="Upload RFP document (.pdf, .docx, .md)"
            />
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-indigo-100 text-indigo-600">
              <svg
                className="h-5 w-5"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth={2}
              >
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="17 8 12 3 7 8" />
                <line x1="12" y1="3" x2="12" y2="15" />
              </svg>
            </div>
            <p className="mt-3 text-sm font-semibold text-slate-800">
              {selectedFileName && isSubmitting
                ? `Uploading & scrubbing ${selectedFileName}...`
                : 'Drag & drop client RFP here, or click to browse'}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Supports <span className="font-mono font-medium">.pdf</span>,{' '}
              <span className="font-mono font-medium">.docx</span>, and{' '}
              <span className="font-mono font-medium">.md</span> requirement
              schedules
            </p>
          </div>
        </div>

        {/* Client Masking + Sample Quickstart */}
        <div className="flex flex-col justify-between gap-4 lg:col-span-5">
          <div>
            <label
              htmlFor="client-terms-input"
              className="block text-xs font-semibold uppercase tracking-wider text-slate-700"
            >
              Client Names to Mask (Optional)
            </label>
            <input
              id="client-terms-input"
              type="text"
              value={clientTerms}
              onChange={(e) => setClientTerms(e.target.value)}
              disabled={isSubmitting}
              placeholder="e.g. Bank XYZ, Horizon Bank (comma-separated)"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
              Scrubbed to <code className="font-mono">[CLIENT]</code> alongside
              account numbers, IFSC, PAN, Aadhaar, emails, phones &amp; pricing
              tables prior to model invocation.
            </p>
            <label className="mt-2.5 inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                data-testid="stop-on-nobid-checkbox"
                checked={stopOnNoBid}
                disabled={isSubmitting}
                onChange={(e) => setStopOnNoBid(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              <span>Auto-halt on NO-BID (save reasoning tokens)</span>
            </label>
          </div>

          <div className="rounded-xl border border-indigo-100 bg-indigo-50/60 p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-indigo-950">
                Synthetic Benchmark Fixture
              </span>
              <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700">
                15 Trade Finance Reqs
              </span>
            </div>
            <button
              type="button"
              data-testid="load-sample-btn"
              disabled={isSubmitting}
              onClick={() => void onStartSample(clientTerms, stopOnNoBid)}
              className="mt-2.5 flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSubmitting ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  <span>Launching 5-Stage Swarm...</span>
                </>
              ) : (
                <>
                  <span>Load Sample Trade Finance RFP</span>
                  <span aria-hidden="true">&rarr;</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {displayError && (
        <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">
          {displayError}
        </div>
      )}
    </section>
  );
};
