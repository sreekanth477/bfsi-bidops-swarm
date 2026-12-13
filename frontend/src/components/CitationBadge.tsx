import React from 'react';
import { formatPageRef } from '../api';
import type { Citation } from '../types';

interface CitationBadgeProps {
  citation: Citation;
  onInspect: (citation: Citation) => void;
  compact?: boolean;
}

export const CitationBadge: React.FC<CitationBadgeProps> = ({
  citation,
  onInspect,
  compact = false,
}) => {
  const pageLabel = formatPageRef(citation.page_ref);

  return (
    <button
      type="button"
      onClick={() => onInspect(citation)}
      title={`Inspect ${citation.req_id} (${pageLabel}) source chunk & KB evidence`}
      className={`inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/90 font-mono font-semibold text-indigo-800 shadow-2xs transition hover:border-indigo-400 hover:bg-indigo-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 ${
        compact ? 'px-1.5 py-0.5 text-[11px]' : 'px-2 py-0.5 text-xs'
      }`}
    >
      <span>{citation.req_id}</span>
      <span className="text-indigo-400" aria-hidden="true">
        &middot;
      </span>
      <span className="text-indigo-600">{pageLabel}</span>
    </button>
  );
};
