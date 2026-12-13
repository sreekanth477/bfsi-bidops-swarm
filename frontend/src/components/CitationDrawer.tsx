import React, { useEffect } from 'react';
import { formatPageRef } from '../api';
import type {
  BidOpsState,
  CitationInspectionTarget,
  FitScore,
  KBChunk,
  RfpChunk,
} from '../types';

interface CitationDrawerProps {
  target: CitationInspectionTarget | null;
  state: BidOpsState | null;
  effectiveScore?: FitScore;
  effectiveNotes?: string;
  onClose: () => void;
}

export const CitationDrawer: React.FC<CitationDrawerProps> = ({
  target,
  state,
  effectiveScore,
  effectiveNotes,
  onClose,
}) => {
  useEffect(() => {
    if (!target) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [target, onClose]);

  if (!target || !state) return null;

  const { citation, highlightKbChunkId } = target;
  const req = state.requirements.find((r) => r.req_id === citation.req_id);
  const fitGap = state.fit_gap.find(
    (fg) => fg.citation.req_id === citation.req_id,
  );

  // Collect KB evidence chunks associated with this requirement (plus any directly clicked chunk)
  const refIds = new Set<string>(fitGap?.reference_chunk_ids ?? []);
  if (highlightKbChunkId) {
    refIds.add(highlightKbChunkId);
  }
  const kbChunks: KBChunk[] = [];
  for (const id of refIds) {
    const found = state.kb_evidence[id];
    if (found) kbChunks.push(found);
  }

  // Match RFP source chunks by req_id mention (in text or table_rows) first, then page_ref
  const exactReqChunks: RfpChunk[] = [];
  const pageRefChunks: RfpChunk[] = [];
  const normalizedTargetPage = formatPageRef(citation.page_ref);

  for (const chunk of state.chunks) {
    const mentionsInText = chunk.text
      .toUpperCase()
      .includes(citation.req_id.toUpperCase());
    const mentionsInTable =
      chunk.table_rows?.some((row) =>
        Object.values(row).some((val) =>
          String(val).toUpperCase().includes(citation.req_id.toUpperCase()),
        ),
      ) ?? false;

    if (mentionsInText || mentionsInTable) {
      exactReqChunks.push(chunk);
    } else if (formatPageRef(chunk.page_ref) === normalizedTargetPage) {
      pageRefChunks.push(chunk);
    }
  }

  const matchedChunks =
    exactReqChunks.length > 0 ? exactReqChunks : pageRefChunks;

  const displayScore = effectiveScore ?? fitGap?.score;
  const displayNotes = effectiveNotes ?? fitGap?.architect_notes ?? '';

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Traceability inspection for ${citation.req_id}`}
    >
      <div
        className="flex h-full w-full max-w-2xl flex-col border-l border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 bg-slate-900 px-6 py-4 text-white">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-indigo-500/25 px-2.5 py-0.5 font-mono text-sm font-bold text-indigo-200 ring-1 ring-indigo-400/40">
                {citation.req_id} &middot; {formatPageRef(citation.page_ref)}
              </span>
              {req && (
                <>
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-xs font-medium text-slate-200 ring-1 ring-slate-700">
                    {req.category}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 text-xs font-semibold ${
                      req.mandatory
                        ? 'bg-rose-500/20 text-rose-200 ring-1 ring-rose-400/30'
                        : 'bg-slate-700 text-slate-300'
                    }`}
                  >
                    {req.mandatory ? 'Mandatory' : 'Optional'}
                  </span>
                </>
              )}
            </div>
            <h2 className="mt-1.5 text-base font-semibold text-white">
              Requirement Traceability &amp; Grounded Evidence
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
            aria-label="Close citation drawer"
          >
            <svg
              className="h-5 w-5"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
            >
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Drawer Body */}
        <div className="flex-1 space-y-6 overflow-y-auto p-6">
          {/* Requirement Summary */}
          <section className="rounded-lg border border-slate-200 bg-slate-50 p-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Parsed Requirement Specification
            </h3>
            {req ? (
              <p className="mt-1.5 text-sm leading-relaxed text-slate-900">
                {req.summary}
              </p>
            ) : (
              <p className="mt-1.5 text-sm italic text-amber-700">
                No matching requirement record found for {citation.req_id}.
              </p>
            )}
          </section>

          {/* Fit-Gap & Vendor Notes */}
          {fitGap && (
            <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Fit-Gap &amp; Vendor Capability Assessment
                </h3>
                <div className="flex items-center gap-2">
                  {displayScore && (
                    <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-800 ring-1 ring-indigo-200">
                      Score: {displayScore}
                    </span>
                  )}
                  <span className="font-mono text-xs text-slate-500">
                    Confidence: {Math.round(fitGap.confidence * 100)}%
                  </span>
                </div>
              </div>

              <p className="mt-2 text-sm leading-relaxed text-slate-700">
                {fitGap.rationale}
              </p>

              {Object.keys(fitGap.vendor_notes).length > 0 && (
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {Object.entries(fitGap.vendor_notes).map(([vendor, note]) => (
                    <div
                      key={vendor}
                      className="rounded border border-slate-200 bg-slate-50/80 px-3 py-2 text-xs"
                    >
                      <span className="font-bold text-slate-800">
                        {vendor}:
                      </span>{' '}
                      <span className="text-slate-600">{note}</span>
                    </div>
                  ))}
                </div>
              )}

              {displayNotes.trim().length > 0 && (
                <div className="mt-3 rounded border border-indigo-200 bg-indigo-50/60 px-3 py-2 text-xs text-indigo-950">
                  <span className="font-semibold">Architect Notes: </span>
                  {displayNotes}
                </div>
              )}
            </section>
          )}

          {/* Grounded Banking-RAG Evidence */}
          <section>
            <div className="mb-2.5 flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Banking-RAG Knowledge Base Evidence ({kbChunks.length})
              </h3>
              <span className="text-[11px] text-slate-400">
                Guardrail #2: Hybrid Dense + BM25 Retrieval
              </span>
            </div>

            {kbChunks.length === 0 ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                No grounded vendor capability chunks retrieved from{' '}
                <code className="font-mono font-semibold">banking-rag</code>.
                Per Guardrail #2, ungrounded items default to{' '}
                <strong>Needs SME</strong> verification.
              </div>
            ) : (
              <div className="space-y-3">
                {kbChunks.map((kb) => {
                  const isHighlighted = highlightKbChunkId === kb.chunk_id;
                  return (
                    <div
                      key={kb.chunk_id}
                      className={`rounded-lg border p-3.5 transition ${
                        isHighlighted
                          ? 'border-indigo-500 bg-indigo-50/40 ring-2 ring-indigo-500/20'
                          : 'border-slate-200 bg-white'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2 text-xs">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                            {kb.chunk_id.slice(0, 12)}
                          </span>
                          <span className="rounded bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                            {kb.domain}
                          </span>
                          <span className="font-medium text-slate-600">
                            {kb.source}
                            {kb.section ? ` § ${kb.section}` : ''}
                          </span>
                        </div>
                        <span className="font-mono text-[11px] text-slate-500">
                          RRF Score: {kb.score.toFixed(3)}
                        </span>
                      </div>
                      <pre className="mt-2.5 max-h-56 overflow-y-auto whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
                        {kb.text}
                      </pre>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* RFP Source Chunks */}
          <section>
            <div className="mb-2.5 flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Masked RFP Source Chunks ({matchedChunks.length})
              </h3>
              <span className="text-[11px] text-slate-400">
                Guardrail #3: PII-Scrubbed Ingest
              </span>
            </div>

            {matchedChunks.length === 0 ? (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs text-slate-500">
                No source chunks matched {citation.req_id} or{' '}
                {formatPageRef(citation.page_ref)}.
              </div>
            ) : (
              <div className="space-y-3">
                {matchedChunks.map((chunk) => {
                  const matchingRows =
                    chunk.table_rows?.filter((row) =>
                      Object.values(row).some((val) =>
                        String(val)
                          .toUpperCase()
                          .includes(citation.req_id.toUpperCase()),
                      ),
                    ) ?? [];

                  return (
                    <div
                      key={chunk.chunk_id}
                      className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                        <span className="font-mono font-semibold text-slate-700">
                          Chunk {chunk.chunk_id} &middot;{' '}
                          {formatPageRef(chunk.page_ref)}
                        </span>
                        {chunk.section && (
                          <span className="text-slate-600">
                            Section: {chunk.section}
                          </span>
                        )}
                      </div>

                      {matchingRows.length > 0 && (
                        <div className="mt-2.5 space-y-1.5 rounded border border-indigo-200 bg-white p-2.5 text-xs">
                          <div className="font-semibold text-indigo-900">
                            Matched RFP Table Row
                          </div>
                          {matchingRows.map((row, idx) => (
                            <div
                              key={idx}
                              className="grid grid-cols-1 gap-1 sm:grid-cols-2"
                            >
                              {Object.entries(row).map(([k, v]) => (
                                <div key={k}>
                                  <span className="font-semibold text-slate-600">
                                    {k}:
                                  </span>{' '}
                                  <span className="text-slate-800">{v}</span>
                                </div>
                              ))}
                            </div>
                          ))}
                        </div>
                      )}

                      <pre className="mt-2.5 max-h-48 overflow-y-auto whitespace-pre-wrap font-mono text-xs leading-relaxed text-slate-700">
                        {chunk.text}
                      </pre>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};
