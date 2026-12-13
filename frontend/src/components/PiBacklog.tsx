import React, { useMemo } from 'react';
import type { Citation, Epic, SafePlan } from '../types';
import { CitationBadge } from './CitationBadge';

interface PiBacklogProps {
  safePlan: SafePlan;
  onInspectCitation: (citation: Citation) => void;
}

export const PiBacklog: React.FC<PiBacklogProps> = ({
  safePlan,
  onInspectCitation,
}) => {
  const piGroups = useMemo(() => {
    const grouped = new Map<number, Epic[]>();
    for (const epic of safePlan.epics) {
      const list = grouped.get(epic.pi) ?? [];
      list.push(epic);
      grouped.set(epic.pi, list);
    }
    return Array.from(grouped.entries()).sort(([a], [b]) => a - b);
  }, [safePlan.epics]);

  return (
    <section
      data-testid="pi-backlog"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            SAFe Program Increment (PI) Delivery Backlog
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Requirement-traceable Epics, User Stories, sprint sizing &amp;
            regulatory cutover buffers
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 px-3 py-1.5 text-center">
            <div className="text-[10px] font-bold uppercase tracking-wider text-indigo-600">
              Total Story Points
            </div>
            <div className="font-mono text-sm font-bold text-indigo-950">
              {safePlan.total_story_points} SP
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-center">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Est. Sprints
            </div>
            <div className="font-mono text-sm font-bold text-slate-900">
              {safePlan.estimated_sprints} Sprints
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-center">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              PIs / Epics
            </div>
            <div className="font-mono text-sm font-bold text-slate-900">
              {piGroups.length} PI &middot; {safePlan.epics.length} Epics
            </div>
          </div>
        </div>
      </div>

      {/* PI Groups */}
      <div className="mt-4 space-y-5">
        {piGroups.map(([piNumber, epics]) => {
          const piPoints = epics.reduce(
            (acc, ep) =>
              acc + ep.stories.reduce((sAcc, st) => sAcc + st.story_points, 0),
            0,
          );

          return (
            <div
              key={piNumber}
              className="rounded-xl border border-slate-200 bg-slate-50/50 p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
                <div className="flex items-center gap-2">
                  <span className="rounded-md bg-slate-900 px-2.5 py-1 font-mono text-xs font-bold text-white">
                    PI {piNumber}
                  </span>
                  <span className="text-xs font-semibold text-slate-700">
                    {epics.length} {epics.length === 1 ? 'Epic' : 'Epics'}
                  </span>
                </div>
                <span className="font-mono text-xs font-semibold text-indigo-700">
                  {piPoints} SP Subtotal
                </span>
              </div>

              <div className="mt-3 space-y-3">
                {epics.map((epic) => {
                  const epicPoints = epic.stories.reduce(
                    (sum, s) => sum + s.story_points,
                    0,
                  );

                  return (
                    <div
                      key={epic.epic_id}
                      className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="rounded bg-indigo-100 px-2 py-0.5 font-mono text-xs font-bold text-indigo-800">
                              {epic.epic_id}
                            </span>
                            <h3 className="text-sm font-bold text-slate-900">
                              {epic.title}
                            </h3>
                          </div>
                          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            <span className="text-[11px] font-medium text-slate-400">
                              Epic Citations:
                            </span>
                            {epic.citations.map((cit) => (
                              <CitationBadge
                                key={`${epic.epic_id}-${cit.req_id}-${cit.page_ref}`}
                                citation={cit}
                                onInspect={onInspectCitation}
                                compact
                              />
                            ))}
                          </div>
                        </div>
                        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-800">
                          {epicPoints} SP
                        </span>
                      </div>

                      {epic.stories.length > 0 && (
                        <div className="mt-3 divide-y divide-slate-100 border-t border-slate-100 pt-2">
                          {epic.stories.map((story) => (
                            <div
                              key={story.story_id}
                              className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-[11px] font-semibold text-slate-500">
                                  {story.story_id}
                                </span>
                                <span className="text-slate-800">
                                  {story.title}
                                </span>
                              </div>
                              <div className="flex flex-wrap items-center gap-1.5">
                                {story.citations.map((cit) => (
                                  <CitationBadge
                                    key={`${story.story_id}-${cit.req_id}-${cit.page_ref}`}
                                    citation={cit}
                                    onInspect={onInspectCitation}
                                    compact
                                  />
                                ))}
                                <span className="ml-1 rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-bold text-slate-700">
                                  {story.story_points} SP
                                </span>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      {/* Delivery Assumptions */}
      {safePlan.assumptions.length > 0 && (
        <div className="mt-5 rounded-lg border border-slate-200 bg-slate-50 p-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600">
            Delivery &amp; Estimation Assumptions ({safePlan.assumptions.length}
            )
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-slate-700">
            {safePlan.assumptions.map((assumption, idx) => (
              <li key={idx}>{assumption}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};
