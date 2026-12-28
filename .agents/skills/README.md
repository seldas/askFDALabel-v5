# AskFDALabel v5 — AI Development Skills (`.agents/skills/`)

Tool-agnostic, reusable procedural guides following the open **Agent Skills (`SKILL.md`)** convention. Works across Antigravity, Codex, Claude Code, Cursor, Windsurf, and GitHub Copilot without vendor lock-in.

> **Orientation first:** Before applying any skill, check [AGENTS.md](../../AGENTS.md) and [documents/AI_CODEBASE_MAP.md](../../documents/AI_CODEBASE_MAP.md).

## Available Skills

| Skill | When to Use |
|---|---|
| [`add-backend-endpoint`](add-backend-endpoint/SKILL.md) | Adding or modifying Flask routes in `backend/dashboard/routes/api/` or feature blueprints |
| [`add-frontend-tool`](add-frontend-tool/SKILL.md) | Adding a new Next.js page/tool, wiring `platform/registry.ts`, or splitting UI panels |
| [`add-feature-gate`](add-feature-gate/SKILL.md) | Adding or updating role/guest access controls across backend + frontend |
| [`add-mcp-tool`](add-mcp-tool/SKILL.md) | Adding MCP v2.0 tools/prompts/resources (`/api/mcp`) and Label Copilot capabilities |
| [`add-db-change`](add-db-change/SKILL.md) | Modifying PostgreSQL `public` or `labeling` schemas, models, DB scripts, or Celery tasks |
| [`verify-and-deploy`](verify-and-deploy/SKILL.md) | Running pre-commit security/lint/route checks, restarting containers, and verifying health |
| [`update_db`](update_db/SKILL.md) | Checking, downloading, and importing public FDA datasets (Orange Book, EPC, DailyMed SPL, UNII) |

## Authoring Rules for New Skills

1. Place each skill in `.agents/skills/<kebab-case-name>/SKILL.md` with YAML frontmatter (`name`, `description`).
2. Keep each `SKILL.md` concise (**≤ 120 lines**) and grounded in real file paths and commands.
3. Avoid tool-specific commands or symlinks so skills remain portable across macOS, Linux, and Windows.
4. Register any new skill in this `README.md` and the Skills table in `AGENTS.md`.
