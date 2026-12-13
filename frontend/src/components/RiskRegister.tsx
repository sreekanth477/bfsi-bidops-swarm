import React, { useMemo } from 'react';
import {
  SEVERITIES,
  type Citation,
  type RiskItem,
  type Severity,
} from '../types';
import { CitationBadge } from './CitationBadge';

interface RiskRegisterProps {
  risks: RiskItem[];
  revisionCount: number;
  maxRevisions: number;
  onInspectCitation: (citation: Citation) => void;
}

const SEVERITY_ORDER: Record<Severity, number> = {
  Critical: 0,
  High: 1,
  Medium: 2,
  Low: 3,
};

function severityBadgeStyles(severity: Severity): string {
  switch (severity) {
    case 'Critical':
      return 'bg-rose-600 text-white ring-rose-700';
    case 'High':
      return 'bg-orange-100 text-orange-900 ring-orange-300';
    case 'Medium':
      return 'bg-amber-100 text-amber-900 ring-amber-300';
    case 'Low':
      return 'bg-slate-100 text-slate-700 ring-slate-300';
  }
}

function severityCardBorder(severity: Severity): string {
  switch (severity) {
    case 'Critical':
      return 'border-rose-300 bg-rose-50/30';
    case 'High':
      return 'border-orange-200 bg-orange-50/20';
    case 'Medium':
      return 'border-amber-200 bg-white';
    case 'Low':
      return 'border-slate-200 bg-white';
  }
}

export const RiskRegister: React.FC<RiskRegisterProps> = ({
  risks,
  revisionCount,
  maxRevisions,
  onInspectCitation,
}) => {
  const sortedRisks = useMemo(() => {
    return [...risks].sort(
      (a, b) =>
        (SEVERITY_ORDER[a.severity] ?? 99) -
        (SEVERITY_ORDER[b.severity] ?? 99),
    );
  }, [risks]);

  const counts = useMemo(() => {
    const map: Record<Severity, number> = {
      Critical: 0,
      High: 0,
      Medium: 0,
      Low: 0,
    };
    for (const r of risks) {
      map[r.severity] = (map[r.severity] ?? 0) + 1;
    }
    return map;
  }, [risks]);

  return (
    <section
      data-testid="risk-register"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-base font-bold text-slate-900">
              Red-Team Compliance &amp; Delivery Risk Register
            </h2>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
              {risks.length} {risks.length === 1 ? 'Finding' : 'Findings'}
            </span>
            {revisionCount > 0 && (
              <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-200">
                Audit Passes: {revisionCount} (max revisions: {maxRevisions})
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Audited against RBI KYC/AML, Data Localization, ISO 20022 MT-to-MX
            coexistence &amp; SAFe cutover realism
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {SEVERITIES.map((sev) => (
            <span
              key={sev}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold ring-1 ${severityBadgeStyles(
                sev,
              )}`}
            >
              {sev}: {counts[sev]}
            </span>
          ))}
        </div>
      </div>

      {sortedRisks.length === 0 ? (
        <div className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-xs font-medium text-emerald-900">
          No open Red-Team risks flagged for this revision.
        </div>
      ) : (
        <div className="mt-4 space-y-3">
          {sortedRisks.map((risk) => (
            <div
              key={risk.risk_id}
              className={`rounded-xl border p-4 transition ${severityCardBorder(
                risk.severity,
              )}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded px-2 py-0.5 text-xs font-bold uppercase tracking-wide ring-1 ${severityBadgeStyles(
                      risk.severity,
                    )}`}
                  >
                    {risk.severity}
                  </span>
                  <span className="font-mono text-xs font-bold text-slate-700">
                    {risk.risk_id}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">
                    {risk.category}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {risk.citations.map((cit) => (
                    <CitationBadge
                      key={`${risk.risk_id}-${cit.req_id}-${cit.page_ref}`}
                      citation={cit}
                      onInspect={onInspectCitation}
                      compact
                    />
                  ))}
                </div>
              </div>

              <div className="mt-2.5 grid grid-cols-1 gap-3 md:grid-cols-2">
                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    Risk Finding
                  </div>
                  <p className="mt-0.5 text-xs leading-relaxed text-slate-800">
                    {risk.description}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200/80 bg-slate-50/80 p-2.5">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-emerald-800">
                    Recommended Mitigation
                  </div>
                  <p className="mt-0.5 text-xs leading-relaxed text-slate-700">
                    {risk.mitigation}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
};
