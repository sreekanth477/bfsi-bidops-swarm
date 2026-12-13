---
trigger: glob
globs: "frontend/**/*.ts, frontend/**/*.tsx"
description: "React, Tailwind, Mermaid, and Lovable-compatible UI standards for the BidOps workbench."
---
# Frontend Workbench Standards

- **Stack Compatibility:** Use React + TypeScript + Vite + Tailwind CSS so components stay portable to the `smart-sree-solutions` Lovable/GitHub setup.
- **Live Swarm Visibility:** Render a 4-stage pipeline tracker (`RFP Decomposer -> Fit-Gap -> SAFe Architect -> Red-Team`) subscribed to the FastAPI SSE stream.
- **HITL Review Surface:** Make the Fit-Gap table inline-editable (Score: `Out-of-Box` | `Config` | `Custom Build` | `Needs SME`, plus Architect Notes) with an explicit **Approve & Export** button that resumes the paused LangGraph thread.
- **Diagram Rendering:** Render SAFe Architect Mermaid blocks via `mermaid` with graceful fallback to raw code on syntax errors.
- **Citation Badges:** Display clickable `req_id` + `page_ref` pills beside every Fit-Gap row and Red-Team risk item.
