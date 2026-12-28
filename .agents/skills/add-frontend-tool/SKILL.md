---
name: add-frontend-tool
description: Add or refactor a Next.js App Router page, UI tool, or management panel in AskFDALabel v5 while preserving FetchPrefix routing, the central tool registry, and <=500-line components.
---

# Add or Refactor a Frontend Tool / Page

## 1. Central Tool Catalog (One Source of Truth)

Never hand-code tool links in headers, sidebars, or toolboxes. Register every user-facing tool once:

1. **URL builder:** Add route helper in `frontend/app/platform/context.ts` returning a **base-path-relative** path (e.g., `/mytool?...`).
2. **Tool definition:** Add a `ToolDef` entry to `TOOLS` in `frontend/app/platform/registry.ts` specifying `id`, `href(ctx)`, `contexts`, optional `featureKey`, optional `requires`, and `applies(ctx)`.
3. **Path prefix awareness:** If introducing a new top-level route directory under `frontend/app/<route>/`, add `"/<route>"` to `DASHBOARD_PREFIXES` in `frontend/app/FetchPrefix.tsx`.

## 2. Critical Path-Prefix Rule (`FetchPrefix.tsx`)

The app runs under `/fdalabel-v3` with APIs under `/fdalabel-v3_api`, rewritten at runtime by `FetchPrefix.tsx` and `next.config.ts`:
- **DO:** Call `fetch('/api/dashboard/...')` and return plain `/mytool` paths in `platform/context.ts`.
- **DO NOT:** Hand-prefix `fetch()` calls with `withApiBase()` or wrap registry `href`s in `withAppBase()` (causes double-prefixing).

## 3. Component Structure (Target ≤ 500 Lines/File)

- Keep `page.tsx` as a thin shell (auth/feature guard + layout + tab/state wiring).
- Extract panels, modals, types (`types.ts`), and shared hooks (`use*.ts`) into sibling files — follow `frontend/app/management/` as the reference pattern.
- Wrap gated pages in `<RequireFeature feature="<key>">` (`frontend/app/components/RequireFeature.tsx`).
- Use existing CSS design tokens (`var(--fdl-ink)`, `var(--fdl-line)`, `var(--fdl-canvas)`, etc.) rather than hardcoded hex colors (`frontend/scripts/check-hardcoded-colors.js`).

## 4. Documentation & Verification

1. Update `documents/AI_CODEBASE_MAP.md` if adding a new route directory or management panel.
2. Run TypeScript type checking:

```bash
docker exec fdalabel-v3-frontend npm run lint
# or locally:
cd frontend && npm run lint
```

Ensure `tsc --noEmit` exits with **0 errors**.
