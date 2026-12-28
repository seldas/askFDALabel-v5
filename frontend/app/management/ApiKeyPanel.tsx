'use client';

import { useState } from 'react';

interface ApiKeyPanelProps {
  apiKey: string | null;
  apiServerHost?: string | null;
  generatingKey: boolean;
  revokingKey: boolean;
  onGenerateApiKey: () => Promise<boolean> | void;
  onRevokeApiKey: () => Promise<boolean> | void;
}

const CODE_BLOCK_STYLE: React.CSSProperties = {
  background: 'var(--fdl-ink)',
  color: 'var(--fdl-canvas)',
  padding: '0.85rem 1rem',
  borderRadius: '2px',
  fontSize: '0.8rem',
  overflowX: 'auto',
  fontFamily: 'monospace',
};

export function ApiKeyPanel({
  apiKey,
  apiServerHost,
  generatingKey,
  revokingKey,
  onGenerateApiKey,
  onRevokeApiKey,
}: ApiKeyPanelProps) {
  const [showKey, setShowKey] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);
  const [showApiExamples, setShowApiExamples] = useState(false);

  const apiHost = apiServerHost || process.env.NEXT_PUBLIC_API_SERVER_HOST || 'localhost';
  const displayKey = showKey && apiKey ? apiKey : 'YOUR_API_KEY';

  const handleCopyApiKey = () => {
    if (!apiKey) return;
    navigator.clipboard.writeText(apiKey);
    setCopiedKey(true);
    setTimeout(() => setCopiedKey(false), 2000);
  };

  const handleGenerate = async () => {
    const ok = await onGenerateApiKey();
    if (ok) setShowKey(false);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '2rem' }}>
      {/* API KEY MANAGEMENT CARD */}
      <section className="mgmt-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
          <div>
            <h2 className="section-title" style={{ margin: 0 }}>API Access &amp; Keys</h2>
            <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.9rem', margin: '4px 0 0 0' }}>
              Generate your personal API key for authenticating RESTful search queries to askFDALabel.
            </p>
          </div>
        </div>

        {apiKey ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
            <div style={{
              background: 'var(--fdl-canvas)',
              border: '1px solid var(--fdl-line)',
              borderRadius: '2px',
              padding: '1.25rem',
              display: 'flex',
              flexDirection: 'column',
              gap: '0.75rem',
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
                  Personal REST API Key
                </span>
                <span style={{
                  fontSize: '0.7rem',
                  fontWeight: 800,
                  padding: '2px 8px',
                  borderRadius: '2px',
                  background: 'var(--fdl-green-050)',
                  color: 'var(--fdl-green)',
                }}>
                  ACTIVE
                </span>
              </div>

              <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
                <div style={{ flex: 1, position: 'relative', display: 'flex', alignItems: 'center' }}>
                  <input
                    type={showKey ? 'text' : 'password'}
                    readOnly
                    value={apiKey}
                    style={{
                      width: '100%',
                      padding: '0.65rem 0.85rem',
                      paddingRight: '4.5rem',
                      borderRadius: '2px',
                      border: '1px solid var(--fdl-line)',
                      background: 'white',
                      fontFamily: 'monospace',
                      fontSize: '0.9rem',
                      color: 'var(--fdl-ink)',
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowKey(!showKey)}
                    style={{
                      position: 'absolute',
                      right: '8px',
                      padding: '4px 8px',
                      fontSize: '0.75rem',
                      background: 'transparent',
                      border: 'none',
                      color: 'var(--fdl-canvas0)',
                      cursor: 'pointer',
                      fontWeight: 600,
                    }}
                  >
                    {showKey ? 'Hide' : 'Reveal'}
                  </button>
                </div>

                <button
                  type="button"
                  onClick={handleCopyApiKey}
                  className="btn-primary"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '0.65rem 1.25rem',
                    borderRadius: '2px',
                    fontWeight: 700,
                    fontSize: '0.85rem',
                  }}
                >
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                  </svg>
                  {copiedKey ? 'Copied!' : 'Copy Key'}
                </button>
              </div>

              <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--fdl-canvas0)' }}>
                Keep your API key secure. Authenticate requests by sending the header{' '}
                <code style={{ background: 'var(--fdl-line)', padding: '1px 5px', borderRadius: '2px' }}>
                  X-API-Key: {showKey ? apiKey : 'your_key'}
                </code>{' '}
                or{' '}
                <code style={{ background: 'var(--fdl-line)', padding: '1px 5px', borderRadius: '2px' }}>
                  Authorization: Bearer {showKey ? apiKey : 'your_key'}
                </code>.
              </p>
            </div>

            <div style={{ display: 'flex', gap: '1rem', justifyContent: 'flex-end', marginTop: '0.5rem' }}>
              <button
                type="button"
                onClick={onRevokeApiKey}
                disabled={revokingKey}
                className="btn-ghost"
                style={{ color: 'var(--fdl-red)', borderColor: 'var(--fdl-red)' }}
              >
                {revokingKey ? 'Revoking...' : 'Revoke Key'}
              </button>
              <button
                type="button"
                onClick={handleGenerate}
                disabled={generatingKey}
                className="btn-ghost"
                style={{ color: 'var(--fdl-blue-700)', borderColor: 'var(--fdl-line)' }}
              >
                {generatingKey ? 'Regenerating...' : 'Regenerate New Key'}
              </button>
            </div>
          </div>
        ) : (
          <div style={{
            padding: '2.5rem 1.5rem',
            textAlign: 'center',
            background: 'var(--fdl-canvas)',
            borderRadius: '2px',
            border: '1px dashed var(--fdl-line)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '1rem',
          }}>
            <div style={{
              width: '48px',
              height: '48px',
              borderRadius: '50%',
              background: 'var(--fdl-blue-050)',
              color: 'var(--fdl-blue-700)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}>
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="7.5" cy="15.5" r="5.5"></circle>
                <path d="m11.5 11.5 8.5-8.5"></path>
                <path d="m16 4 4 4"></path>
              </svg>
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 700, color: 'var(--fdl-ink)' }}>
                No API Key Generated
              </h3>
              <p style={{ margin: '6px 0 0 0', color: 'var(--fdl-canvas0)', fontSize: '0.85rem', maxWidth: '460px' }}>
                Generate your exclusive API key to query drug labels programmatically using standard RESTful HTTP requests.
              </p>
            </div>
            <button
              type="button"
              onClick={handleGenerate}
              disabled={generatingKey}
              className="btn-primary"
              style={{ padding: '0.65rem 1.5rem', borderRadius: '2px', fontWeight: 700 }}
            >
              {generatingKey ? 'Generating Key...' : 'Generate API Key'}
            </button>
          </div>
        )}
      </section>

      {/* API USAGE & QUICK START DOCUMENTATION */}
      <section className="mgmt-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
          <div>
            <h2 className="section-title" style={{ margin: 0 }}>REST API Quick Start &amp; Code Examples</h2>
            <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.84rem', margin: '4px 0 0' }}>
              Endpoint URLs, curl commands, and Python examples using your key.
            </p>
          </div>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setShowApiExamples(v => !v)}
            style={{ padding: '6px 12px', fontSize: '0.8rem', whiteSpace: 'nowrap' }}
          >
            {showApiExamples ? 'Hide Examples ▴' : 'Show Examples ▾'}
          </button>
        </div>

        {showApiExamples && (
          <div style={{ marginTop: '1.25rem', borderTop: '1px solid var(--fdl-line)', paddingTop: '1.25rem' }}>
            <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.9rem', marginBottom: '1rem' }}>
              The askFDALabel REST API provides direct querying over the official CDER-CBER Oracle labeling database.
            </p>

            <div style={{
              background: '#eff6ff',
              border: '1px solid #bfdbfe',
              borderLeft: '4px solid #2563eb',
              padding: '1rem 1.25rem',
              borderRadius: '2px',
              marginBottom: '1.5rem',
            }}>
              <div style={{ fontWeight: 800, color: '#1e40af', marginBottom: '4px', fontSize: '0.92rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span>🚀</span>
                <span>Development Server API Endpoint</span>
              </div>
              <p style={{ margin: '0 0 6px 0', fontSize: '0.88rem', color: '#1e3a8a', lineHeight: 1.55 }}>
                Current Server Address:{' '}
                <code style={{ background: '#dbeafe', color: '#1e40af', padding: '2px 6px', borderRadius: '2px', fontWeight: 700, fontFamily: 'monospace' }}>
                  {apiHost}/fdalabel-v3_api/api/v1/...
                </code>
              </p>
              <div style={{
                background: '#fef3c7',
                border: '1px solid #fde68a',
                padding: '6px 10px',
                borderRadius: '2px',
                fontSize: '0.82rem',
                color: '#92400e',
                lineHeight: 1.45,
              }}>
                ⚠️ <strong>Critical Path Notice:</strong> The server API route prefix is{' '}
                <strong><code>/fdalabel-v3_api/api/</code></strong> (using <code>fdalabel-v3_api/api</code>, <em>not</em> <code>fdalabel-v3/api</code>).
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
              <div style={{ background: 'var(--fdl-canvas)', padding: '1rem 1.25rem', borderRadius: '2px', border: '1px solid var(--fdl-line)' }}>
                <div style={{ fontWeight: 800, fontSize: '0.9rem', color: 'var(--fdl-ink)', marginBottom: '0.5rem' }}>
                  Primary Endpoints ({apiHost})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', fontSize: '0.85rem', fontFamily: 'monospace' }}>
                  <div><span style={{ color: 'var(--fdl-green)', fontWeight: 800 }}>GET</span> /fdalabel-v3_api/api/v1/search?q=diabetes&amp;limit=20</div>
                  <div><span style={{ color: 'var(--fdl-blue-700)', fontWeight: 800 }}>POST</span> /fdalabel-v3_api/api/v1/search (JSON payload)</div>
                  <div><span style={{ color: 'var(--fdl-green)', fontWeight: 800 }}>GET</span> /fdalabel-v3_api/api/v1/labels/:set_id_or_spl_id <span style={{ color: 'var(--fdl-canvas0)', fontSize: '0.78rem' }}>(Metadata + Full XML)</span></div>
                  <div><span style={{ color: 'var(--fdl-green)', fontWeight: 800 }}>GET</span> /fdalabel-v3_api/api/v1/sections/:set_id_or_spl_id?loinc_code=34066-1,34067-9 <span style={{ color: 'var(--fdl-canvas0)', fontSize: '0.78rem' }}>(Section XMLs)</span></div>
                  <div><span style={{ color: 'var(--fdl-green)', fontWeight: 800 }}>GET</span> /fdalabel-v3_api/api/v1/pvlabeling/:set_id_or_spl_id <span style={{ color: 'var(--fdl-canvas0)', fontSize: '0.78rem' }}>(PV-Profile Adverse Events Table JSON)</span></div>
                  <div><span style={{ color: 'var(--fdl-green)', fontWeight: 800 }}>GET</span> /fdalabel-v3_api/api/v1/status</div>
                </div>
              </div>

              {[
                {
                  title: '1. Full-Text Search',
                  code: `curl -X GET "https://${apiHost}/fdalabel-v3_api/api/v1/search?q=myocardial+infarction&limit=10" \\\n  -H "X-API-Key: ${displayKey}"`,
                },
                {
                  title: '2. Product Identifier / Application Number Search',
                  code: `curl -X GET "https://${apiHost}/fdalabel-v3_api/api/v1/search?appl_num=NDA021436&limit=5" \\\n  -H "X-API-Key: ${displayKey}"`,
                },
                {
                  title: '3. Extract Targeted Section XMLs by LOINC Code (Boxed Warning, Indications, etc.)',
                  code: `# Multi-section query (34066-1 Boxed Warning & 34067-9 Indications)\ncurl -X GET "https://${apiHost}/fdalabel-v3_api/api/v1/sections/7e606a5b-010e-4050-bf6c-6712b32bbbc4?loinc_code=34066-1,34067-9" \\\n  -H "X-API-Key: ${displayKey}"`,
                },
                {
                  title: '4. PV-Profile / PV Labeling Adverse Event Table (JSON corresponding to CSV export)',
                  code: `# Returns adverse events, severity tiers, frequencies, MedDRA PTs, and leftover matches\ncurl -X GET "https://${apiHost}/fdalabel-v3_api/api/v1/pvlabeling/7e606a5b-010e-4050-bf6c-6712b32bbbc4" \\\n  -H "X-API-Key: ${displayKey}"`,
                },
                {
                  title: '5. Retrieve Label Metadata and Full SPL XML',
                  code: `curl -X GET "https://${apiHost}/fdalabel-v3_api/api/v1/labels/7e606a5b-010e-4050-bf6c-6712b32bbbc4" \\\n  -H "X-API-Key: ${displayKey}"`,
                },
                {
                  title: '6. Python Integration Example (Fetch PV-Profile Adverse Events Table)',
                  code: `import requests\n\nbase_url = "https://${apiHost}/fdalabel-v3_api/api/v1"\nheaders = {"X-API-Key": "${displayKey}"}\n\nset_id = "7e606a5b-010e-4050-bf6c-6712b32bbbc4"\npv_resp = requests.get(f"{base_url}/pvlabeling/{set_id}", headers=headers)\n\nif pv_resp.status_code == 200:\n    data = pv_resp.json()\n    print(f"Total Adverse Events: {data['summary']['total_adverse_events']}")\n    for ae in data.get("adverse_events", []):\n        print(f"[{ae['severity_tier_label']}] {ae['side_effect_pt']} ({ae['drug_frequency']}) - {ae['meddra_soc']}")\nelse:\n    err = pv_resp.json()\n    print("Notice:", err.get("message"))\n    print("Generate here:", err.get("pv_profile_tool_url"))`,
                },
              ].map((ex) => (
                <div key={ex.title}>
                  <div style={{ fontWeight: 700, fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', marginBottom: '4px' }}>
                    {ex.title}
                  </div>
                  <pre style={CODE_BLOCK_STYLE}>{ex.code}</pre>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
