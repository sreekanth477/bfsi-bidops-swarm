import React, { useMemo, useState } from 'react';
import {
  FIT_SCORES,
  VENDORS,
  type BidOpsState,
  type Citation,
  type CitationInspectionTarget,
  type FitScore,
} from '../types';
import { CitationBadge } from './CitationBadge';

export interface LocalRowDraft {
  score: FitScore;
  architect_notes: string;
}

interface FitGapTableProps {
  state: BidOpsState;
  drafts: Record<string, LocalRowDraft>;
  pendingEditCount: number;
  isApproved: boolean;
  onChangeScore: (reqId: string, score: FitScore) => void;
  onChangeNotes: (reqId: string, notes: string) => void;
  onResetEdits: () => void;
  onInspectCitation: (target: CitationInspectionTarget) => void;
}

function scoreSelectClasses(score: FitScore): string {
  switch (score) {
    case 'Out-of-Box':
      return 'border-emerald-300 bg-emerald-50 text-emerald-900 focus:border-emerald-500 focus:ring-emerald-500/25';
    case 'Config':
      return 'border-sky-300 bg-sky-50 text-sky-900 focus:border-sky-500 focus:ring-sky-500/25';
    case 'Custom Build':
      return 'border-amber-300 bg-amber-50 text-amber-900 focus:border-amber-500 focus:ring-amber-500/25';
    case 'Needs SME':
      return 'border-purple-300 bg-purple-50 text-purple-900 focus:border-purple-500 focus:ring-purple-500/25';
  }
}

function scoreBadgeClasses(score: FitScore): string {
  switch (score) {
    case 'Out-of-Box':
      return 'bg-emerald-50 text-emerald-800 ring-emerald-200';
    case 'Config':
      return 'bg-sky-50 text-sky-800 ring-sky-200';
    case 'Custom Build':
      return 'bg-amber-50 text-amber-800 ring-amber-200';
    case 'Needs SME':
      return 'bg-purple-50 text-purple-800 ring-purple-200';
  }
}

export const FitGapTable: React.FC<FitGapTableProps> = ({
  state,
  drafts,
  pendingEditCount,
  isApproved,
  onChangeScore,
  onChangeNotes,
  onResetEdits,
  onInspectCitation,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [scoreFilter, setScoreFilter] = useState<FitScore | 'ALL'>('ALL');
  const [mandatoryOnly, setMandatoryOnly] = useState<boolean>(false);
  const [editedOnly, setEditedOnly] = useState<boolean>(false);
  const [hoveredKbKey, setHoveredKbKey] = useState<string | null>(null);

  const reqMap = useMemo(() => {
    const map = new Map<
      string,
      { category: string; mandatory: boolean; summary: string }
    >();
    for (const r of state.requirements) {
      map.set(r.req_id, {
        category: r.category,
        mandatory: r.mandatory,
        summary: r.summary,
      });
    }
    return map;
  }, [state.requirements]);

  const scoreCounts = useMemo(() => {
    const counts: Record<FitScore, number> = {
      'Out-of-Box': 0,
      Config: 0,
      'Custom Build': 0,
      'Needs SME': 0,
    };
    for (const item of state.fit_gap) {
      const effective = drafts[item.citation.req_id]?.score ?? item.score;
      counts[effective] += 1;
    }
    return counts;
  }, [state.fit_gap, drafts]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return state.fit_gap.filter((item) => {
      const reqId = item.citation.req_id;
      const effectiveScore = drafts[reqId]?.score ?? item.score;
      const effectiveNotes = drafts[reqId]?.architect_notes ?? item.architect_notes;
      if (scoreFilter !== 'ALL' && effectiveScore !== scoreFilter) {
        return false;
      }
      const reqInfo = reqMap.get(reqId);
      if (mandatoryOnly && !reqInfo?.mandatory) {
        return false;
      }
      if (
        editedOnly &&
        !item.human_edited &&
        effectiveScore === item.score &&
        effectiveNotes === item.architect_notes
      ) {
        return false;
      }
      if (!q) return true;
      const haystack = [
        reqId,
        reqInfo?.category ?? '',
        reqInfo?.summary ?? '',
        item.rationale,
        effectiveNotes,
        ...Object.values(item.vendor_notes),
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [state.fit_gap, drafts, scoreFilter, mandatoryOnly, editedOnly, searchQuery, reqMap]);

  const handleCitationClick = (citation: Citation) => {
    onInspectCitation({ citation });
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
      {/* Traceability Flags Alert (Guardrail #1) */}
      {state.traceability_flags.length > 0 && (
        <div className="border-b border-rose-200 bg-rose-50 px-5 py-3.5 text-xs text-rose-900">
          <div className="flex items-center gap-2 font-bold">
            <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-rose-600 text-[11px] text-white">
              !
            </span>
            <span>
              Guardrail #1 Traceability Flags ({state.traceability_flags.length}
              )
            </span>
          </div>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-7">
            {state.traceability_flags.map((flag, idx) => (
              <li key={idx}>{flag}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Card Header & Controls */}
      <div className="flex flex-col gap-3 border-b border-slate-200 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-base font-bold text-slate-900">
                Fit-Gap &amp; Build-vs-Buy Matrix
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                {state.fit_gap.length} Requirements
              </span>
              {pendingEditCount > 0 && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-semibold text-indigo-800 ring-1 ring-indigo-300">
                  <span className="h-1.5 w-1.5 rounded-full bg-indigo-600" />
                  {pendingEditCount} pending architect{' '}
                  {pendingEditCount === 1 ? 'edit' : 'edits'}
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Grounded against Finastra, Temenos, Finacle &amp; AWS via{' '}
              <code className="font-mono">banking-rag</code>. Click any citation
              or KB chunk pill to audit source evidence.
            </p>
          </div>

          {pendingEditCount > 0 && !isApproved && (
            <button
              type="button"
              onClick={onResetEdits}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
            >
              Reset Pending Edits
            </button>
          )}
        </div>

        {/* Distribution Bar */}
        {state.fit_gap.length > 0 && (
          <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100">
            {scoreCounts['Out-of-Box'] > 0 && (
              <div
                style={{ width: `${(scoreCounts['Out-of-Box'] / state.fit_gap.length) * 100}%` }}
                className="bg-emerald-500 transition-all"
                title={`Out-of-Box: ${scoreCounts['Out-of-Box']}`}
              />
            )}
            {scoreCounts.Config > 0 && (
              <div
                style={{ width: `${(scoreCounts.Config / state.fit_gap.length) * 100}%` }}
                className="bg-sky-500 transition-all"
                title={`Config: ${scoreCounts.Config}`}
              />
            )}
            {scoreCounts['Custom Build'] > 0 && (
              <div
                style={{ width: `${(scoreCounts['Custom Build'] / state.fit_gap.length) * 100}%` }}
                className="bg-amber-500 transition-all"
                title={`Custom Build: ${scoreCounts['Custom Build']}`}
              />
            )}
            {scoreCounts['Needs SME'] > 0 && (
              <div
                style={{ width: `${(scoreCounts['Needs SME'] / state.fit_gap.length) * 100}%` }}
                className="bg-purple-500 transition-all"
                title={`Needs SME: ${scoreCounts['Needs SME']}`}
              />
            )}
          </div>
        )}

        {/* Filter Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              data-testid="mandatory-only-btn"
              onClick={() => setMandatoryOnly((v) => !v)}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                mandatoryOnly
                  ? 'bg-rose-700 text-white'
                  : 'bg-rose-50 text-rose-800 hover:bg-rose-100'
              }`}
            >
              Mandatory Only
            </button>
            <button
              type="button"
              onClick={() => setEditedOnly((v) => !v)}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                editedOnly
                  ? 'bg-indigo-700 text-white'
                  : 'bg-indigo-50 text-indigo-800 hover:bg-indigo-100'
              }`}
            >
              Edited Only
            </button>
            <span className="mx-0.5 h-4 w-px bg-slate-200" />
            <button
              type="button"
              onClick={() => setScoreFilter('ALL')}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                scoreFilter === 'ALL'
                  ? 'bg-slate-900 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              All ({state.fit_gap.length})
            </button>
            {FIT_SCORES.map((sc) => (
              <button
                key={sc}
                type="button"
                onClick={() =>
                  setScoreFilter((prev) => (prev === sc ? 'ALL' : sc))
                }
                className={`rounded-md px-2.5 py-1 text-xs font-semibold ring-1 transition ${
                  scoreFilter === sc
                    ? 'bg-indigo-600 text-white ring-indigo-600'
                    : scoreBadgeClasses(sc)
                }`}
              >
                {sc} ({scoreCounts[sc]})
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-64">
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter req ID, category, vendor..."
              className="w-full rounded-lg border border-slate-300 bg-slate-50/70 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>
        </div>
      </div>

      {/* Responsive Table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1160px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-600">
              <th className="px-3.5 py-3">Citation</th>
              <th className="px-3 py-3">Category</th>
              <th className="px-2.5 py-3">Mandatory</th>
              <th className="w-[24%] px-3.5 py-3">Requirement Summary</th>
              <th className="w-[140px] px-3 py-3">Score</th>
              <th className="px-2.5 py-3">Conf.</th>
              <th className="w-[20%] px-3.5 py-3">Vendor Notes</th>
              <th className="px-3 py-3">KB Evidence</th>
              <th className="w-[18%] px-3.5 py-3">Architect Notes</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {filteredItems.map((item) => {
              const reqId = item.citation.req_id;
              const reqInfo = reqMap.get(reqId);
              const draft = drafts[reqId];
              const currentScore = draft?.score ?? item.score;
              const currentNotes =
                draft?.architect_notes ?? item.architect_notes;

              const isPendingLocalEdit =
                currentScore !== item.score ||
                currentNotes !== item.architect_notes;
              const isEdited = isPendingLocalEdit || item.human_edited;

              const ungroundedNonSme =
                item.reference_chunk_ids.length === 0 &&
                currentScore !== 'Needs SME';

              // Assemble vendor entries preserving canonical vendor ordering first
              const orderedVendors: Array<[string, string]> = [];
              for (const v of VENDORS) {
                const note = item.vendor_notes[v];
                if (note) orderedVendors.push([v, note]);
              }
              for (const [k, v] of Object.entries(item.vendor_notes)) {
                if (!(VENDORS as readonly string[]).includes(k) && v) {
                  orderedVendors.push([k, v]);
                }
              }

              return (
                <tr
                  key={reqId}
                  data-testid={`fitgap-row-${reqId}`}
                  className={`align-top transition ${
                    isPendingLocalEdit
                      ? 'bg-indigo-50/45 shadow-[inset_3px_0_0_0_#4f46e5]'
                      : item.human_edited
                        ? 'bg-emerald-50/25 shadow-[inset_3px_0_0_0_#059669]'
                        : 'hover:bg-slate-50/70'
                  }`}
                >
                  {/* Citation */}
                  <td className="whitespace-nowrap px-3.5 py-3.5">
                    <div className="flex flex-col items-start gap-1">
                      <CitationBadge
                        citation={item.citation}
                        onInspect={handleCitationClick}
                      />
                      {isEdited && (
                        <span
                          className={`rounded px-1.5 py-0.2 text-[10px] font-bold uppercase tracking-wide ${
                            isPendingLocalEdit
                              ? 'bg-indigo-100 text-indigo-800'
                              : 'bg-emerald-100 text-emerald-800'
                          }`}
                        >
                          {isPendingLocalEdit ? 'Edited (Pending)' : 'Approved Edit'}
                        </span>
                      )}
                    </div>
                  </td>

                  {/* Category */}
                  <td className="px-3 py-3.5 font-medium text-slate-700">
                    {reqInfo?.category ?? 'General'}
                  </td>

                  {/* Mandatory */}
                  <td className="whitespace-nowrap px-2.5 py-3.5">
                    {reqInfo?.mandatory ?? true ? (
                      <span className="inline-block rounded bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200">
                        Mandatory
                      </span>
                    ) : (
                      <span className="inline-block rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        Optional
                      </span>
                    )}
                  </td>

                  {/* Requirement Summary + Rationale */}
                  <td className="px-3.5 py-3.5">
                    <p className="font-medium leading-snug text-slate-900">
                      {reqInfo?.summary ?? item.rationale}
                    </p>
                    {reqInfo?.summary && (
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                        <span className="font-semibold text-slate-600">
                          Rationale:
                        </span>{' '}
                        {item.rationale}
                      </p>
                    )}
                  </td>

                  {/* Score Select */}
                  <td className="px-3 py-3.5">
                    <select
                      data-testid={`score-select-${reqId}`}
                      aria-label={`Fit-Gap score for ${reqId}`}
                      value={currentScore}
                      disabled={isApproved}
                      onChange={(e) =>
                        onChangeScore(reqId, e.target.value as FitScore)
                      }
                      className={`w-full rounded-lg border px-2.5 py-1.5 text-xs font-semibold shadow-2xs transition focus:outline-none focus:ring-2 disabled:cursor-not-allowed disabled:opacity-75 ${scoreSelectClasses(
                        currentScore,
                      )}`}
                    >
                      {FIT_SCORES.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                    {ungroundedNonSme && (
                      <p className="mt-1 text-[10px] font-medium leading-tight text-amber-700">
                        Guardrail #2: No KB chunk attached; backend requires
                        &ldquo;Needs SME&rdquo;.
                      </p>
                    )}
                  </td>

                  {/* Confidence */}
                  <td className="whitespace-nowrap px-2.5 py-3.5">
                    <div className="font-mono text-xs font-semibold text-slate-800">
                      {Math.round(item.confidence * 100)}%
                    </div>
                    <div className="mt-1 h-1.5 w-12 overflow-hidden rounded-full bg-slate-200">
                      <div
                        className="h-full rounded-full bg-indigo-600"
                        style={{
                          width: `${Math.min(100, Math.max(0, Math.round(item.confidence * 100)))}%`,
                        }}
                      />
                    </div>
                  </td>

                  {/* Vendor Notes */}
                  <td className="px-3.5 py-3.5">
                    {orderedVendors.length === 0 ? (
                      <span className="italic text-slate-400">
                        No vendor notes
                      </span>
                    ) : (
                      <div className="space-y-1">
                        {orderedVendors.map(([vendor, note]) => (
                          <div
                            key={vendor}
                            className="leading-snug text-[11px] text-slate-600"
                          >
                            <span className="font-bold text-slate-800">
                              {vendor}:
                            </span>{' '}
                            <span>{note}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </td>

                  {/* KB Evidence Chunk Pills */}
                  <td className="px-3 py-3.5">
                    {item.reference_chunk_ids.length === 0 ? (
                      <span className="inline-block rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-500">
                        0 chunks
                      </span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {item.reference_chunk_ids.map((chunkId) => {
                          const kb = state.kb_evidence[chunkId];
                          const hoverKey = `${reqId}:${chunkId}`;
                          const isHovered = hoveredKbKey === hoverKey;
                          const shortLabel = kb?.section
                            ? `${kb.domain}:${chunkId.slice(0, 6)}`
                            : chunkId.slice(0, 8);

                          return (
                            <div key={chunkId} className="relative">
                              <button
                                type="button"
                                onMouseEnter={() => setHoveredKbKey(hoverKey)}
                                onMouseLeave={() =>
                                  setHoveredKbKey((cur) =>
                                    cur === hoverKey ? null : cur,
                                  )
                                }
                                onFocus={() => setHoveredKbKey(hoverKey)}
                                onBlur={() =>
                                  setHoveredKbKey((cur) =>
                                    cur === hoverKey ? null : cur,
                                  )
                                }
                                onClick={() =>
                                  onInspectCitation({
                                    citation: item.citation,
                                    highlightKbChunkId: chunkId,
                                  })
                                }
                                className="rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700 transition hover:border-indigo-400 hover:bg-indigo-50 hover:text-indigo-800"
                              >
                                {shortLabel}
                              </button>

                              {isHovered && kb && (
                                <div className="pointer-events-none absolute right-0 bottom-full z-40 mb-1.5 w-72 rounded-lg border border-slate-700 bg-slate-900 p-2.5 text-[11px] text-slate-100 shadow-xl">
                                  <div className="flex items-center justify-between gap-2 border-b border-slate-700 pb-1">
                                    <span className="font-semibold text-indigo-300">
                                      {kb.source}
                                    </span>
                                    <span className="font-mono text-[10px] text-slate-400">
                                      {kb.domain} &middot;{' '}
                                      {kb.score.toFixed(2)}
                                    </span>
                                  </div>
                                  {kb.section && (
                                    <div className="mt-1 font-semibold text-slate-300">
                                      {kb.section}
                                    </div>
                                  )}
                                  <p className="mt-1 line-clamp-4 whitespace-pre-wrap text-slate-300">
                                    {kb.text.slice(0, 220)}
                                    {kb.text.length > 220 ? '…' : ''}
                                  </p>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </td>

                  {/* Architect Notes */}
                  <td className="px-3.5 py-3.5">
                    <textarea
                      data-testid={`notes-${reqId}`}
                      aria-label={`Architect notes for ${reqId}`}
                      rows={2}
                      value={currentNotes}
                      disabled={isApproved}
                      onChange={(e) => onChangeNotes(reqId, e.target.value)}
                      placeholder="Add architect override rationale..."
                      className="w-full resize-y rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-600"
                    />
                  </td>
                </tr>
              );
            })}

            {filteredItems.length === 0 && (
              <tr>
                <td
                  colSpan={9}
                  className="px-6 py-8 text-center text-sm text-slate-500"
                >
                  No Fit-Gap requirements match the current filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
};
