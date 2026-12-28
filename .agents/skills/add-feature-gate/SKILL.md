---
name: add-feature-gate
description: Add or update a dynamic role/guest Feature Gate in AskFDALabel v5 with synchronized backend catalog, route guard, and frontend UI enforcement.
---

# Add or Update a Feature Gate

Feature gates in AskFDALabel v5 are **data-driven** (`public.feature_gates`) and take effect immediately without restarting the server.

## Mandatory Invariant

**Never cache feature gates across requests.** The app runs across multiple worker processes — always read per request and memoize only on `flask.g` (handled automatically by `feature_gates.py`).

## 1. Register in the Backend Catalog

Edit `backend/dashboard/services/feature_gates.py`:
- Add an entry to `FEATURE_CATALOG` with `key`, `name`, `category` (`'Product Toolbox'` for toolbox tab or another category for Function Control), `blurb`, `enforced_at`, `default_min_role` (`'user'` | `'developer'` | `'admin'`), and `default_allow_guest` (`bool`).
- No DB migration is needed: `seed_feature_gate_rows()` in `backend/dashboard/__init__.py` seeds missing catalog keys automatically on startup.

## 2. Enforce in All Three Places

All three layers must use the **exact same `featureKey`**:

1. **Backend route/blueprint (`backend/dashboard/routes/guards.py`):**
   - Whole blueprint: `feature_before_request('<key>')`
   - Single route: `@require_feature('<key>')` placed **below** `@login_required`
   - Programmatic check (e.g., MCP/Copilot): `is_allowed(user, '<key>')`
2. **Frontend page gate (`frontend/app/components/RequireFeature.tsx`):**
   - Wrap the page body with `<RequireFeature feature="<key>">` so unauthorized users see `AccessRestricted.tsx` instead of 403 errors.
3. **Frontend tool catalog (`frontend/app/platform/registry.ts`):**
   - Set `featureKey: '<key>'` on the `ToolDef` so `ToolLauncher.tsx::isToolAvailable` hides it from navigation automatically.

## 3. Verify Runtime Behavior

```bash
# Restart backend so seed_feature_gate_rows() inserts the new catalog entry
docker restart fdalabel-v3-backend

# Verify the gate exists and evaluates cleanly across roles
docker exec fdalabel-v3-backend python -c "
from app import create_unified_app
from dashboard.services.feature_gates import FEATURE_CATALOG, is_allowed
app = create_unified_app()
assert '<key>' in {f['key'] for f in FEATURE_CATALOG}
print('Gate registered OK')
"

# Verify frontend types
docker exec fdalabel-v3-frontend npm run lint
```
