'use client';

import { useEffect, useState } from 'react';
import { useUser } from '../context/UserContext';

export type ApiEndpointId = 'status' | 'search' | 'labels' | 'sections' | 'pvlabeling';

interface ApiSpec {
  id: ApiEndpointId;
  method: 'GET' | 'POST';
  supportsPost?: boolean;
  path: string;
  description: string;
  defaultParams?: Record<string, string>;
  defaultBody?: string;
  buildUrl: (params: Record<string, string>) => string;
  buildPython: (host: string, apiKey: string, method: 'GET' | 'POST', params: Record<string, string>, body: string) => string;
}

const DEFAULT_SET_ID = '7e606a5b-010e-4050-bf6c-6712b32bbbc4';

const SPECS: Record<ApiEndpointId, ApiSpec> = {
  status: {
    id: 'status',
    method: 'GET',
    path: '/api/v1/status',
    description: 'Check API operational status, Oracle CDER-CBER connectivity, and your authenticated user.',
    buildUrl: () => '/api/v1/status',
    buildPython: (host, apiKey) => `import requests

url = "https://${host}/fdalabel-v3_api/api/v1/status"
headers = {"X-API-Key": "${apiKey}"}

resp = requests.get(url, headers=headers, timeout=15)
resp.raise_for_status()
print(resp.json())`,
  },
  search: {
    id: 'search',
    method: 'GET',
    supportsPost: true,
    path: '/api/v1/search',
    description: 'Search CDER-CBER drug labels by full text, product name, identifier, or structured JSON criteria.',
    defaultParams: {
      q: 'myocardial infarction',
      product_name: '',
      appl_num: '',
      limit: '5',
      page: '1',
    },
    defaultBody: JSON.stringify(
      {
        product_name: 'metformin',
        section: '34066-1',
        limit: 5,
        page: 1,
      },
      null,
      2,
    ),
    buildUrl: (params) => {
      const sp = new URLSearchParams();
      for (const [k, v] of Object.entries(params)) {
        if (v.trim()) sp.set(k, v.trim());
      }
      const qs = sp.toString();
      return qs ? `/api/v1/search?${qs}` : '/api/v1/search';
    },
    buildPython: (host, apiKey, method, params, body) => {
      if (method === 'POST') {
        return `import requests

url = "https://${host}/fdalabel-v3_api/api/v1/search"
headers = {
    "X-API-Key": "${apiKey}",
    "Content-Type": "application/json",
}
payload = ${body}

resp = requests.post(url, headers=headers, json=payload, timeout=30)
resp.raise_for_status()
data = resp.json()
print("Total:", data["pagination"]["total"])
for item in data["results"]:
    print(item["set_id"], item.get("product_names"))`;
      }
      const activeParams = Object.entries(params).filter(([, v]) => v.trim());
      const pyDict = activeParams.length
        ? `{\n${activeParams.map(([k, v]) => `    "${k}": "${v.trim()}",`).join('\n')}\n}`
        : '{"limit": 5}';
      return `import requests

url = "https://${host}/fdalabel-v3_api/api/v1/search"
headers = {"X-API-Key": "${apiKey}"}
params = ${pyDict}

resp = requests.get(url, headers=headers, params=params, timeout=30)
resp.raise_for_status()
data = resp.json()
print("Total:", data["pagination"]["total"])
for item in data["results"]:
    print(item["set_id"], item.get("product_names"))`;
    },
  },
  labels: {
    id: 'labels',
    method: 'GET',
    path: '/api/v1/labels/<set_id_or_spl_id>',
    description: 'Fetch label metadata and full SPL XML content for a Set ID or SPL ID (GUID).',
    defaultParams: {
      id: DEFAULT_SET_ID,
    },
    buildUrl: (params) => `/api/v1/labels/${encodeURIComponent((params.id || DEFAULT_SET_ID).trim())}`,
    buildPython: (host, apiKey, _method, params) => {
      const id = (params.id || DEFAULT_SET_ID).trim();
      return `import requests

set_id = "${id}"
url = f"https://${host}/fdalabel-v3_api/api/v1/labels/{set_id}"
headers = {"X-API-Key": "${apiKey}"}

resp = requests.get(url, headers=headers, timeout=30)
resp.raise_for_status()
data = resp.json()
print(data["label"]["product_names"])
print("XML length:", len(data.get("xml_content") or ""))`;
    },
  },
  sections: {
    id: 'sections',
    method: 'GET',
    supportsPost: true,
    path: '/api/v1/sections/<set_id_or_spl_id>',
    description: 'Extract targeted SPL section XML snippets by LOINC code (e.g., 34066-1 Boxed Warning, 34067-9 Indications).',
    defaultParams: {
      id: DEFAULT_SET_ID,
      loinc_code: '34066-1,34067-9',
    },
    defaultBody: JSON.stringify({ loinc_code: ['34066-1', '34067-9'] }, null, 2),
    buildUrl: (params) => {
      const id = encodeURIComponent((params.id || DEFAULT_SET_ID).trim());
      const loinc = (params.loinc_code || '').trim();
      return loinc ? `/api/v1/sections/${id}?loinc_code=${encodeURIComponent(loinc)}` : `/api/v1/sections/${id}`;
    },
    buildPython: (host, apiKey, method, params, body) => {
      const id = (params.id || DEFAULT_SET_ID).trim();
      if (method === 'POST') {
        return `import requests

set_id = "${id}"
url = f"https://${host}/fdalabel-v3_api/api/v1/sections/{set_id}"
headers = {"X-API-Key": "${apiKey}", "Content-Type": "application/json"}
payload = ${body}

resp = requests.post(url, headers=headers, json=payload, timeout=30)
resp.raise_for_status()
for sec in resp.json()["sections"]:
    print(sec.get("loinc_code"), sec.get("title"))`;
      }
      const loinc = (params.loinc_code || '34066-1,34067-9').trim();
      return `import requests

set_id = "${id}"
url = f"https://${host}/fdalabel-v3_api/api/v1/sections/{set_id}"
headers = {"X-API-Key": "${apiKey}"}
params = {"loinc_code": "${loinc}"}

resp = requests.get(url, headers=headers, params=params, timeout=30)
resp.raise_for_status()
for sec in resp.json()["sections"]:
    print(sec.get("loinc_code"), sec.get("title"))`;
    },
  },
  pvlabeling: {
    id: 'pvlabeling',
    method: 'GET',
    path: '/api/v1/pvlabeling/<set_id_or_spl_id>',
    description: 'Retrieve cached PV-Profile adverse events table, severity tiers, MedDRA PTs, and leftover terms as JSON.',
    defaultParams: {
      id: DEFAULT_SET_ID,
    },
    buildUrl: (params) => `/api/v1/pvlabeling/${encodeURIComponent((params.id || DEFAULT_SET_ID).trim())}`,
    buildPython: (host, apiKey, _method, params) => {
      const id = (params.id || DEFAULT_SET_ID).trim();
      return `import requests

set_id = "${id}"
url = f"https://${host}/fdalabel-v3_api/api/v1/pvlabeling/{set_id}"
headers = {"X-API-Key": "${apiKey}"}

resp = requests.get(url, headers=headers, timeout=30)
resp.raise_for_status()
data = resp.json()
for ae in data.get("adverse_events", []):
    print(ae["severity_tier_label"], ae["side_effect_pt"], ae["drug_frequency"])`;
    },
  },
};

export function WikiApiTester({ endpointId }: { endpointId: ApiEndpointId }) {
  const spec = SPECS[endpointId];
  const { session } = useUser();

  const host = session?.api_server_host || process.env.NEXT_PUBLIC_API_SERVER_HOST || 'localhost';
  const [method, setMethod] = useState<'GET' | 'POST'>(spec.method);
  const [params, setParams] = useState<Record<string, string>>(spec.defaultParams || {});
  const [body, setBody] = useState<string>(spec.defaultBody || '');
  const [apiKeyInput, setApiKeyInput] = useState<string>('');
  const [showKeyInSnippet, setShowKeyInSnippet] = useState(false);

  const [running, setRunning] = useState(false);
  const [statusLine, setStatusLine] = useState<string>('');
  const [isError, setIsError] = useState(false);
  const [durationMs, setDurationMs] = useState<number | null>(null);
  const [responseText, setResponseText] = useState<string>('');
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [copiedPy, setCopiedPy] = useState(false);
  const [copiedResp, setCopiedResp] = useState(false);

  useEffect(() => {
    if (session?.api_key && !apiKeyInput) {
      setApiKeyInput(session.api_key);
    }
  }, [session?.api_key]);

  const relativePath = method === 'POST' && (endpointId === 'search' || endpointId === 'sections')
    ? (endpointId === 'search' ? '/api/v1/search' : `/api/v1/sections/${encodeURIComponent((params.id || DEFAULT_SET_ID).trim())}`)
    : spec.buildUrl(params);

  const fullDisplayUrl = `https://${host}/fdalabel-v3_api${relativePath}`;
  const snippetKey = showKeyInSnippet && apiKeyInput.trim() ? apiKeyInput.trim() : 'YOUR_API_KEY';
  const pythonCode = spec.buildPython(host, snippetKey, method, params, body);

  const copyText = async (text: string, setter: (v: boolean) => void) => {
    try {
      await navigator.clipboard.writeText(text);
      setter(true);
      setTimeout(() => setter(false), 1800);
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  };

  const runLiveRequest = async () => {
    setRunning(true);
    setStatusLine('');
    setIsError(false);
    setResponseText('');
    setDurationMs(null);

    const start = performance.now();
    try {
      const headers: Record<string, string> = {};
      if (apiKeyInput.trim()) {
        headers['X-API-Key'] = apiKeyInput.trim();
      }
      const init: RequestInit = { method, headers, credentials: 'include' };
      if (method === 'POST') {
        headers['Content-Type'] = 'application/json';
        init.body = body;
      }

      const res = await fetch(relativePath, init);
      const elapsed = Math.round(performance.now() - start);
      setDurationMs(elapsed);
      setStatusLine(`${res.status} ${res.statusText}`);
      setIsError(!res.ok);

      const raw = await res.text();
      try {
        const parsed = JSON.parse(raw);
        let formatted = JSON.stringify(parsed, null, 2);
        if (formatted.length > 24000) {
          formatted = `${formatted.slice(0, 24000)}\n\n... [Truncated ${formatted.length - 24000} characters for display]`;
        }
        setResponseText(formatted);
      } catch {
        setResponseText(raw.slice(0, 24000));
      }
    } catch (err) {
      setDurationMs(Math.round(performance.now() - start));
      setStatusLine('Network Error');
      setIsError(true);
      setResponseText(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="wiki-api-workbench">
      <div className="wiki-api-bar">
        <span className={`wiki-api-method wiki-api-method-${method.toLowerCase()}`}>{method}</span>
        <code className="wiki-api-url">{fullDisplayUrl}</code>
        <button type="button" className="wiki-api-copy-btn" onClick={() => copyText(fullDisplayUrl, setCopiedUrl)}>
          {copiedUrl ? 'Copied' : 'Copy URL'}
        </button>
      </div>

      <div className="wiki-api-block">
        <div className="wiki-api-block-head">
          <strong>Python example</strong>
          <div className="wiki-api-block-actions">
            {apiKeyInput.trim() && (
              <label className="wiki-api-inline-check">
                <input
                  type="checkbox"
                  checked={showKeyInSnippet}
                  onChange={e => setShowKeyInSnippet(e.target.checked)}
                />
                Include my API key
              </label>
            )}
            <button type="button" className="wiki-api-copy-btn" onClick={() => copyText(pythonCode, setCopiedPy)}>
              {copiedPy ? 'Copied' : 'Copy Python'}
            </button>
          </div>
        </div>
        <pre className="wiki-code-block"><code>{pythonCode}</code></pre>
      </div>

      <div className="wiki-api-tester">
        <div className="wiki-api-tester-head">
          <div>
            <strong>Live API test console</strong>
            <span>Runs directly against this server’s <code>/fdalabel-v3_api{spec.path}</code></span>
          </div>
          {spec.supportsPost && (
            <div className="wiki-api-method-toggle" role="group" aria-label="HTTP method">
              <button type="button" aria-pressed={method === 'GET'} onClick={() => setMethod('GET')}>GET</button>
              <button type="button" aria-pressed={method === 'POST'} onClick={() => setMethod('POST')}>POST</button>
            </div>
          )}
        </div>

        <div className="wiki-api-inputs">
          <label className="wiki-api-field wiki-api-field-wide">
            <span>X-API-Key (optional if signed in)</span>
            <input
              type="password"
              value={apiKeyInput}
              onChange={e => setApiKeyInput(e.target.value)}
              placeholder="Paste personal API key or leave blank to use current browser session"
            />
          </label>

          {method === 'GET' && spec.defaultParams && Object.keys(spec.defaultParams).map(key => (
            <label className="wiki-api-field" key={key}>
              <span>{key}</span>
              <input
                type="text"
                value={params[key] ?? ''}
                onChange={e => setParams(prev => ({ ...prev, [key]: e.target.value }))}
              />
            </label>
          ))}

          {method === 'POST' && endpointId === 'sections' && (
            <label className="wiki-api-field wiki-api-field-wide">
              <span>set_id_or_spl_id</span>
              <input
                type="text"
                value={params.id ?? ''}
                onChange={e => setParams(prev => ({ ...prev, id: e.target.value }))}
              />
            </label>
          )}

          {method === 'POST' && (
            <label className="wiki-api-field wiki-api-field-wide">
              <span>JSON request body</span>
              <textarea
                rows={6}
                value={body}
                onChange={e => setBody(e.target.value)}
                spellCheck={false}
              />
            </label>
          )}
        </div>

        <div className="wiki-api-run-row">
          <button type="button" className="wiki-api-run-btn" onClick={runLiveRequest} disabled={running}>
            {running ? 'Sending request…' : `Send ${method} request`}
          </button>
          {statusLine && (
            <span className={`wiki-api-status ${isError ? 'is-error' : 'is-ok'}`} role="status">
              {statusLine}{durationMs !== null ? ` · ${durationMs} ms` : ''}
            </span>
          )}
        </div>

        {responseText && (
          <div className="wiki-api-response">
            <div className="wiki-api-block-head">
              <strong>Response</strong>
              <button type="button" className="wiki-api-copy-btn" onClick={() => copyText(responseText, setCopiedResp)}>
                {copiedResp ? 'Copied' : 'Copy JSON'}
              </button>
            </div>
            <pre className="wiki-code-block wiki-code-response"><code>{responseText}</code></pre>
          </div>
        )}
      </div>
    </div>
  );
}
