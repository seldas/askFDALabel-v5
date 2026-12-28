'use client';

import { useCallback, useEffect, useState } from 'react';

interface FeatureGatesPanelProps {
  mode: 'tools' | 'functions';
  onSessionRefresh: () => void;
}

export function FeatureGatesPanel({ mode, onSessionRefresh }: FeatureGatesPanelProps) {
  const [features, setFeatures] = useState<any[]>([]);
  const [featureRoles, setFeatureRoles] = useState<string[]>(['user', 'developer', 'admin']);
  const [loadingFeatures, setLoadingFeatures] = useState(false);
  const [savingFeature, setSavingFeature] = useState<string | null>(null);
  const [featureError, setFeatureError] = useState<string | null>(null);

  const fetchFeatureGates = useCallback(async () => {
    setLoadingFeatures(true);
    setFeatureError(null);
    try {
      const res = await fetch('/api/dashboard/admin/feature_gates');
      const data = await res.json();
      if (res.ok && data.success) {
        setFeatures(data.features || []);
        if (Array.isArray(data.roles) && data.roles.length) {
          setFeatureRoles(data.roles);
        }
      } else {
        setFeatureError(data.error || 'Could not load function controls.');
      }
    } catch {
      setFeatureError('Could not load function controls.');
    } finally {
      setLoadingFeatures(false);
    }
  }, []);

  useEffect(() => {
    fetchFeatureGates();
  }, [fetchFeatureGates]);

  const updateFeatureGate = async (key: string, patch: Record<string, any>) => {
    setSavingFeature(key);
    setFeatureError(null);
    try {
      const res = await fetch(`/api/dashboard/admin/feature_gates/${key}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setFeatures(data.features || []);
        onSessionRefresh();
      } else {
        setFeatureError(data.error || 'Could not update this function.');
      }
    } catch {
      setFeatureError('Could not update this function.');
    } finally {
      setSavingFeature(null);
    }
  };

  const isTools = mode === 'tools';
  const filtered = features.filter((f: any) =>
    isTools ? f.category === 'Product Toolbox' : f.category !== 'Product Toolbox',
  );

  return (
    <div className="mgmt-section">
      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
        <h2 className="section-title" style={{ margin: 0 }}>
          {isTools ? 'Product Toolbox Access Control' : 'Function Control'}
        </h2>
        <button className="btn-ghost" onClick={fetchFeatureGates} disabled={loadingFeatures}>
          {loadingFeatures ? 'Refreshing...' : 'Refresh'}
        </button>
      </div>

      {isTools ? (
        <>
          <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.85rem', lineHeight: 1.6, marginTop: '4px' }}>
            Control which analytical and clinical tools in the label <strong>Product Toolbox</strong> are open to standard users.
            Changes take effect immediately across all active user sessions.
          </p>
          <div style={{ background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '2px', padding: '12px 16px', margin: '14px 0', display: 'flex', alignItems: 'center', gap: '12px' }}>
            <span style={{ fontSize: '1.25rem' }}>🧰</span>
            <div style={{ fontSize: '0.82rem', color: '#166534', lineHeight: 1.5 }}>
              <strong>Default User Open Tools:</strong> DILI Agent, DICT Agent, Compare, Rule of Two.
              <br />
              All other clinical tools (DIRI, PGx, FAERS, Examine, Deep Dive, Archived Versions, Application Profile) are restricted to <em>Developer &amp; Admin</em> by default.
            </div>
          </div>
        </>
      ) : (
        <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.85rem', lineHeight: 1.6, marginTop: '4px' }}>
          Each function below is gated by account role. Changes apply immediately —
          no restart — and reach open sessions within a minute. Both the API and the
          interface read the same rule, so a function you close here cannot be reached
          by calling the endpoint directly.
        </p>
      )}

      {featureError && (
        <div style={{ background: 'var(--fdl-red-050)', color: '#991b1b', padding: '10px 12px', borderRadius: '2px', fontSize: '0.85rem', fontWeight: 600, marginBottom: '12px' }}>
          ⚠️ {featureError}
        </div>
      )}

      {loadingFeatures && features.length === 0 ? (
        <div style={{ padding: '24px', textAlign: 'center', color: 'var(--fdl-muted)' }}>
          {isTools ? 'Loading toolbox tools...' : 'Loading functions...'}
        </div>
      ) : (
        <div className="user-table-wrapper">
          <table className="user-table">
            <thead>
              <tr>
                <th>{isTools ? 'Tool Name & Description' : 'Function'}</th>
                <th style={{ width: isTools ? '180px' : '170px' }}>{isTools ? 'Minimum Role' : 'Minimum role'}</th>
                <th style={{ width: '120px' }}>{isTools ? 'Guest Access' : 'Guest'}</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((f: any) => {
                const changed =
                  f.min_role !== f.default_min_role ||
                  Boolean(f.allow_guest) !== Boolean(f.default_allow_guest);
                const isOpenToUser = f.min_role === 'user';
                return (
                  <tr key={f.key} style={{ opacity: savingFeature === f.key ? 0.6 : 1 }}>
                    <td>
                      <div style={{ fontWeight: 700, color: 'var(--fdl-ink)', display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <span>{f.name}</span>
                        {isTools ? (
                          <span
                            style={{
                              fontSize: '0.65rem',
                              fontWeight: 800,
                              letterSpacing: '0.04em',
                              textTransform: 'uppercase',
                              background: isOpenToUser ? '#dcfce7' : '#f1f5f9',
                              color: isOpenToUser ? '#15803d' : '#64748b',
                              padding: '2px 8px',
                              borderRadius: '2px',
                              border: isOpenToUser ? '1px solid #bbf7d0' : '1px solid #e2e8f0',
                            }}
                          >
                            {isOpenToUser ? '✓ Open to User' : 'Restricted (Dev/Admin)'}
                          </span>
                        ) : (
                          <span style={{ fontSize: '0.6rem', fontWeight: 800, letterSpacing: '0.04em', textTransform: 'uppercase', background: 'var(--fdl-line-soft)', color: 'var(--fdl-canvas0)', padding: '2px 6px', borderRadius: '2px' }}>
                            {f.category}
                          </span>
                        )}
                        {changed && (
                          <span title="Differs from built-in default" style={{ fontSize: '0.6rem', fontWeight: 800, letterSpacing: '0.04em', textTransform: 'uppercase', background: 'var(--fdl-blue-100)', color: 'var(--fdl-blue-700)', padding: '2px 6px', borderRadius: '2px' }}>
                            Customized
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--fdl-canvas0)', marginTop: '2px' }}>{f.blurb}</div>
                      <div style={{ fontSize: '0.7rem', color: 'var(--fdl-muted)', marginTop: '2px' }}>
                        Enforced at {f.enforced_at}
                      </div>
                    </td>
                    <td>
                      <select
                        className="mgmt-select"
                        value={f.min_role}
                        disabled={savingFeature === f.key}
                        onChange={e => updateFeatureGate(f.key, { min_role: e.target.value })}
                      >
                        {featureRoles.map(r => (
                          <option key={r} value={r}>
                            {r.charAt(0).toUpperCase() + r.slice(1)} and above
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      {f.guest_relevant ? (
                        <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.8rem', fontWeight: 600 }}>
                          <input
                            type="checkbox"
                            checked={Boolean(f.allow_guest)}
                            disabled={savingFeature === f.key}
                            onChange={e => updateFeatureGate(f.key, { allow_guest: e.target.checked })}
                          />
                          Allow
                        </label>
                      ) : (
                        <span title="The role requirement already excludes the shared guest account" style={{ fontSize: '0.75rem', color: 'var(--fdl-muted)' }}>
                          n/a
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
