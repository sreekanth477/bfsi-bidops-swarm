import React, { useEffect, useRef, useState } from 'react';

interface ArchitecturePreviewProps {
  mermaidCode: string;
}

let mermaidInitialized = false;

async function loadMermaid() {
  const { default: mermaid } = await import('mermaid');
  if (!mermaidInitialized) {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: 'neutral',
      fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif',
    });
    mermaidInitialized = true;
  }
  return mermaid;
}

export const ArchitecturePreview: React.FC<ArchitecturePreviewProps> = ({
  mermaidCode,
}) => {
  const [svgHtml, setSvgHtml] = useState<string | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [showSource, setShowSource] = useState<boolean>(false);
  const seqRef = useRef<number>(0);

  useEffect(() => {
    let cancelled = false;
    const trimmed = mermaidCode.trim();
    if (!trimmed) {
      setSvgHtml(null);
      setRenderError('No Mermaid diagram source returned by SAFe Architect.');
      return;
    }

    seqRef.current += 1;
    const diagramId = `bidops-arch-${Date.now()}-${seqRef.current}`;

    const runRender = async () => {
      try {
        const mermaid = await loadMermaid();
        if (cancelled) return;
        const { svg } = await mermaid.render(diagramId, trimmed);
        if (!cancelled) {
          setSvgHtml(svg);
          setRenderError(null);
        }
      } catch (err) {
        // Clean up any temporary error element Mermaid v11 may leave in document.body
        const stray =
          document.getElementById(`d${diagramId}`) ??
          document.getElementById(diagramId);
        if (stray) {
          stray.remove();
        }
        if (!cancelled) {
          setSvgHtml(null);
          setRenderError(
            err instanceof Error
              ? err.message
              : 'Mermaid diagram syntax could not be rendered; displaying raw source.',
          );
        }
      }
    };

    void runRender();

    return () => {
      cancelled = true;
    };
  }, [mermaidCode]);

  return (
    <section
      data-testid="mermaid-preview"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3.5">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            Target Solution Architecture (SAFe Architect)
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            COTS Core + Integration Layer + Regulatory Compliance Boundary
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowSource((prev) => !prev)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
        >
          {showSource ? 'Hide Mermaid Source' : 'Toggle Mermaid Source'}
        </button>
      </div>

      {renderError ? (
        <div className="mt-4 space-y-3">
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            <strong>Diagram Fallback Active:</strong> {renderError}
          </div>
          <pre className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900 p-4 font-mono text-xs leading-relaxed text-slate-100">
            <code>{mermaidCode}</code>
          </pre>
        </div>
      ) : (
        <div className="mt-4">
          {svgHtml ? (
            <div
              className="flex justify-center overflow-x-auto rounded-lg border border-slate-100 bg-slate-50/50 p-4 [&_svg]:max-w-full [&_svg]:h-auto"
              dangerouslySetInnerHTML={{ __html: svgHtml }}
            />
          ) : (
            <div className="flex h-44 items-center justify-center rounded-lg border border-slate-100 bg-slate-50 text-xs text-slate-500">
              Rendering Mermaid architecture diagram...
            </div>
          )}

          {showSource && (
            <div className="mt-3">
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Mermaid Source DSL
              </div>
              <pre className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900 p-4 font-mono text-xs leading-relaxed text-slate-100">
                <code>{mermaidCode}</code>
              </pre>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
