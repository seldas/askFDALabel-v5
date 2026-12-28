'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { API_BASE } from '../utils/appPaths';

interface McpToolDef {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
  annotations?: {
    readOnlyHint?: boolean;
    idempotentHint?: boolean;
    destructiveHint?: boolean;
    openWorldHint?: boolean;
  };
}

interface McpPromptArg {
  name: string;
  description?: string;
  required?: boolean;
}

interface McpPromptDef {
  name: string;
  title?: string;
  description?: string;
  arguments?: McpPromptArg[];
}

interface McpResourceDef {
  uri: string;
  name: string;
  description?: string;
  mimeType?: string;
}

interface McpResourceTemplateDef {
  uriTemplate: string;
  name: string;
  description?: string;
  mimeType?: string;
}

interface McpPlaygroundPanelProps {
  apiKey: string | null;
  generatingKey?: boolean;
  onGenerateApiKey?: () => void;
}

const TOOL_SAMPLE_ARGS: Record<string, Record<string, unknown>> = {
  search_by_structure: {
    structure: 'OC[C@H]1O[C@@H](c2ccc(Cl)c(Cc3ccc(O[C@H]4CCOC4)cc3)c2)[C@H](O)[C@@H](O)[C@@H]1O',
    match_type: 'similarity',
    threshold: 0.5,
    rld_only: true,
    include_sections: ['Warnings and Precautions'],
    limit: 5,
  },
  audit_class_labeling: {
    epc: 'Sodium-Glucose Cotransporter 2',
    section_queries: ['Boxed Warning', 'Warnings and Precautions'],
    rld_only: true,
    max_chars_per_section: 600,
    limit: 8,
  },
  search_within_labels: {
    query: 'ketoacidosis',
    epc: 'Sodium-Glucose Cotransporter 2',
    section_queries: ['Warnings and Precautions'],
    rld_only: true,
    max_labels: 8,
    max_snippets_per_label: 2,
  },
  search_labels: {
    drug_name: 'Jardiance',
    rld_only: true,
    target_db: 'local',
    limit: 5,
  },
  read_label_sections: {
    set_id: '59ed43d9-b4e0-72a2-e063-6394a90a327d',
    mode: 'sections',
    section_queries: ['Indications', 'Warnings and Precautions'],
  },
  query_orange_book: {
    query: 'Jardiance',
    rld_only: true,
    limit: 10,
  },
  query_drugtox: {
    query: 'acetaminophen',
    tox_type: 'DILI',
    limit: 5,
  },
  get_label_history: {
    application_number: 'NDA204629',
    limit: 10,
  },
  compare_labels: {
    set_id_a: '59ed43d9-b4e0-72a2-e063-6394a90a327d',
    set_id_b: '59ed43d9-b4e0-72a2-e063-6394a90a327d',
    section_queries: ['Boxed Warning', 'Warnings and Precautions'],
  },
  query_faers_signals: {
    drug_name: 'empagliflozin',
    limit: 10,
  },
};

const SAMPLE_RESOURCE_URIS = [
  'fdalabel://catalog/stats',
  'fdalabel://catalog/loinc-sections',
  'fdalabel://epc/Sodium-Glucose%20Cotransporter%202/rlds',
  'fdalabel://orangebook/204629',
];

type SubTab = 'config' | 'tools' | 'prompts' | 'resources';
type ClientKind = 'cursor' | 'claude' | 'antigravity' | 'vscode' | 'curl';

export const McpPlaygroundPanel: React.FC<McpPlaygroundPanelProps> = ({
  apiKey,
  generatingKey = false,
  onGenerateApiKey,
}) => {
  const [subTab, setSubTab] = useState<SubTab>('tools');
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [serverVersion, setServerVersion] = useState('2.0.0');
  const [protocolVersion, setProtocolVersion] = useState('2025-06-18');
  const [instructions, setInstructions] = useState('');
  const [tools, setTools] = useState<McpToolDef[]>([]);
  const [prompts, setPrompts] = useState<McpPromptDef[]>([]);
  const [resources, setResources] = useState<McpResourceDef[]>([]);
  const [resourceTemplates, setResourceTemplates] = useState<McpResourceTemplateDef[]>([]);

  // Client config state
  const [clientKind, setClientKind] = useState<ClientKind>('cursor');
  const [showKeyInSnippet, setShowKeyInSnippet] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Tool runner state
  const [selectedToolName, setSelectedToolName] = useState<string>('search_by_structure');
  const [toolArgsJson, setToolArgsJson] = useState<string>(
    JSON.stringify(TOOL_SAMPLE_ARGS.search_by_structure, null, 2),
  );
  const [runningTool, setRunningTool] = useState(false);
  const [toolOutput, setToolOutput] = useState<string>('');
  const [toolMeta, setToolMeta] = useState<{ elapsedMs: number; isError: boolean } | null>(null);

  // Prompt runner state
  const [selectedPromptName, setSelectedPromptName] = useState<string>('class-safety-audit');
  const [promptArgs, setPromptArgs] = useState<Record<string, string>>({
    epc: 'Sodium-Glucose Cotransporter 2',
    safety_topic: 'ketoacidosis',
  });
  const [runningPrompt, setRunningPrompt] = useState(false);
  const [promptPreview, setPromptPreview] = useState<string>('');

  // Resource reader state
  const [resourceUri, setResourceUri] = useState<string>('fdalabel://catalog/stats');
  const [readingResource, setReadingResource] = useState(false);
  const [resourceOutput, setResourceOutput] = useState<string>('');

  const mcpEndpointUrl = useMemo(() => {
    if (typeof window === 'undefined') return `${API_BASE}/api/mcp`;
    return `${window.location.origin}${API_BASE}/api/mcp`;
  }, []);

  const mcpRpc = useCallback(async (method: string, params: Record<string, unknown> = {}) => {
    const res = await fetch('/api/mcp', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'MCP-Protocol-Version': '2025-06-18',
      },
      body: JSON.stringify({
        jsonrpc: '2.0',
        id: Date.now(),
        method,
        params,
      }),
    });
    const data = await res.json();
    if (!res.ok || data?.error) {
      throw new Error(data?.error?.message || `HTTP ${res.status}`);
    }
    return data.result;
  }, []);

  const loadCatalog = useCallback(async () => {
    setLoadingCatalog(true);
    setCatalogError(null);
    try {
      const [initRes, toolsRes, promptsRes, resList, tmplList] = await Promise.all([
        mcpRpc('initialize', { protocolVersion: '2025-06-18' }),
        mcpRpc('tools/list'),
        mcpRpc('prompts/list'),
        mcpRpc('resources/list'),
        mcpRpc('resources/templates/list'),
      ]);
      setServerVersion(initRes?.serverInfo?.version || '2.0.0');
      setProtocolVersion(initRes?.protocolVersion || '2025-06-18');
      setInstructions(initRes?.instructions || '');

      const tList: McpToolDef[] = toolsRes?.tools || [];
      setTools(tList);
      if (tList.length > 0 && !tList.some((t) => t.name === selectedToolName)) {
        const first = tList[0].name;
        setSelectedToolName(first);
        setToolArgsJson(JSON.stringify(TOOL_SAMPLE_ARGS[first] || {}, null, 2));
      }

      const pList: McpPromptDef[] = promptsRes?.prompts || [];
      setPrompts(pList);
      setResources(resList?.resources || []);
      setResourceTemplates(tmplList?.resourceTemplates || []);
    } catch (err: unknown) {
      setCatalogError(err instanceof Error ? err.message : 'Failed to load MCP capabilities.');
    } finally {
      setLoadingCatalog(false);
    }
  }, [mcpRpc, selectedToolName]);

  useEffect(() => {
    loadCatalog();
  }, [loadCatalog]);

  const copyText = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
  };

  const selectedTool = useMemo(
    () => tools.find((t) => t.name === selectedToolName) || null,
    [tools, selectedToolName],
  );

  const selectedPrompt = useMemo(
    () => prompts.find((p) => p.name === selectedPromptName) || null,
    [prompts, selectedPromptName],
  );

  const handleSelectTool = (name: string) => {
    setSelectedToolName(name);
    setToolArgsJson(JSON.stringify(TOOL_SAMPLE_ARGS[name] || {}, null, 2));
    setToolOutput('');
    setToolMeta(null);
  };

  const handleRunTool = async () => {
    setRunningTool(true);
    setToolOutput('');
    setToolMeta(null);
    const t0 = performance.now();
    try {
      const parsedArgs = toolArgsJson.trim() ? JSON.parse(toolArgsJson) : {};
      const result = await mcpRpc('tools/call', {
        name: selectedToolName,
        arguments: parsedArgs,
      });
      const elapsedMs = Math.round(performance.now() - t0);
      const isError = Boolean(result?.isError);
      const structured = result?.structuredContent;
      const textOut = structured
        ? JSON.stringify(structured, null, 2)
        : result?.content?.[0]?.text || JSON.stringify(result, null, 2);
      setToolOutput(textOut);
      setToolMeta({ elapsedMs, isError });
    } catch (err: unknown) {
      const elapsedMs = Math.round(performance.now() - t0);
      setToolOutput(JSON.stringify({ error: err instanceof Error ? err.message : String(err) }, null, 2));
      setToolMeta({ elapsedMs, isError: true });
    } finally {
      setRunningTool(false);
    }
  };

  const handlePreviewPrompt = async () => {
    if (!selectedPrompt) return;
    setRunningPrompt(true);
    setPromptPreview('');
    try {
      const res = await mcpRpc('prompts/get', {
        name: selectedPrompt.name,
        arguments: promptArgs,
      });
      const msg = res?.messages?.[0]?.content?.text || JSON.stringify(res, null, 2);
      setPromptPreview(msg);
    } catch (err: unknown) {
      setPromptPreview(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setRunningPrompt(false);
    }
  };

  const handleReadResource = async (targetUri?: string) => {
    const uri = (targetUri ?? resourceUri).trim();
    if (!uri) return;
    setResourceUri(uri);
    setReadingResource(true);
    setResourceOutput('');
    try {
      const res = await mcpRpc('resources/read', { uri });
      setResourceOutput(res?.contents?.[0]?.text || JSON.stringify(res, null, 2));
    } catch (err: unknown) {
      setResourceOutput(JSON.stringify({ error: err instanceof Error ? err.message : String(err) }, null, 2));
    } finally {
      setReadingResource(false);
    }
  };

  const effectiveKeyPlaceholder = useMemo(() => {
    if (!apiKey) return '<YOUR_AFL_LIVE_API_KEY>';
    if (showKeyInSnippet) return apiKey;
    return `${apiKey.slice(0, 10)}••••••••${apiKey.slice(-4)}`;
  }, [apiKey, showKeyInSnippet]);

  const buildConfigSnippet = (kind: ClientKind, includeRealKey: boolean) => {
    const keyVal = includeRealKey && apiKey ? apiKey : effectiveKeyPlaceholder;
    if (kind === 'curl') {
      return `curl -X POST "${mcpEndpointUrl}" \\
  -H "Content-Type: application/json" \\
  -H "MCP-Protocol-Version: ${protocolVersion}" \\
  -H "Authorization: Bearer ${keyVal}" \\
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'`;
    }
    if (kind === 'vscode') {
      return JSON.stringify(
        {
          servers: {
            askFDALabel: {
              type: 'http',
              url: mcpEndpointUrl,
              headers: {
                Authorization: `Bearer ${keyVal}`,
              },
            },
          },
        },
        null,
        2,
      );
    }
    return JSON.stringify(
      {
        mcpServers: {
          askFDALabel: {
            url: mcpEndpointUrl,
            headers: {
              Authorization: `Bearer ${keyVal}`,
            },
          },
        },
      },
      null,
      2,
    );
  };

  const buildToolCurl = () => {
    const keyVal = apiKey && showKeyInSnippet ? apiKey : '<YOUR_AFL_LIVE_API_KEY>';
    let parsed: unknown = {};
    try {
      parsed = toolArgsJson.trim() ? JSON.parse(toolArgsJson) : {};
    } catch {
      parsed = {};
    }
    const body = JSON.stringify({
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: { name: selectedToolName, arguments: parsed },
    });
    return `curl -X POST "${mcpEndpointUrl}" \\\n  -H "Content-Type: application/json" \\\n  -H "MCP-Protocol-Version: ${protocolVersion}" \\\n  -H "Authorization: Bearer ${keyVal}" \\\n  -d '${body}'`;
  };

  const tabButtonStyle = (active: boolean): React.CSSProperties => ({
    padding: '8px 14px',
    borderRadius: '6px',
    border: active ? '1px solid var(--fdl-blue-700, #0759a5)' : '1px solid var(--fdl-line, #d1dce5)',
    background: active ? 'var(--fdl-blue-700, #0759a5)' : 'var(--fdl-surface, #ffffff)',
    color: active ? '#ffffff' : 'var(--fdl-ink, #1e293b)',
    fontWeight: 600,
    fontSize: '0.85rem',
    cursor: 'pointer',
  });

  const codeBoxStyle: React.CSSProperties = {
    background: '#0f172a',
    color: '#e2e8f0',
    padding: '14px 16px',
    borderRadius: '8px',
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    fontSize: '0.8rem',
    lineHeight: 1.5,
    overflowX: 'auto',
    maxHeight: '420px',
    overflowY: 'auto',
    margin: 0,
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      {/* Header Card */}
      <section className="ov-card" style={{ padding: '20px 24px' }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
          <div>
            <h2 style={{ margin: '0 0 4px', fontSize: '1.25rem', fontWeight: 700, color: 'var(--fdl-ink, #0f172a)' }}>
              MCP Server &amp; Playground
            </h2>
            <p style={{ margin: 0, fontSize: '0.875rem', color: 'var(--fdl-muted, #5e6e7c)' }}>
              Inspect and test askFDALabel&apos;s Streamable HTTP MCP endpoint (<code>/api/mcp</code>) and copy ready-to-use client configs.
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <span
              style={{
                padding: '4px 10px',
                borderRadius: '999px',
                fontSize: '0.78rem',
                fontWeight: 600,
                background: catalogError ? '#fef2f2' : '#ecfdf5',
                color: catalogError ? '#991b1b' : '#065f46',
                border: catalogError ? '1px solid #fecaca' : '1px solid #a7f3d0',
              }}
            >
              {loadingCatalog
                ? 'Connecting...'
                : catalogError
                  ? 'Offline'
                  : `v${serverVersion} · MCP ${protocolVersion}`}
            </span>
            {!loadingCatalog && !catalogError && (
              <span style={{ fontSize: '0.8rem', color: 'var(--fdl-muted, #5e6e7c)', fontWeight: 600 }}>
                {tools.length} Tools · {prompts.length} Prompts · {resources.length + resourceTemplates.length} Resources
              </span>
            )}
            <button type="button" className="btn-ghost" onClick={loadCatalog} disabled={loadingCatalog}>
              {loadingCatalog ? 'Refreshing...' : 'Refresh'}
            </button>
          </div>
        </div>

        {catalogError && (
          <div style={{ marginTop: '12px', padding: '10px 14px', borderRadius: '6px', background: '#fef2f2', border: '1px solid #fecaca', color: '#991b1b', fontSize: '0.85rem' }}>
            {catalogError}
          </div>
        )}

        {/* Sub-navigation */}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '16px' }}>
          <button type="button" style={tabButtonStyle(subTab === 'tools')} onClick={() => setSubTab('tools')}>
            Tools Playground ({tools.length})
          </button>
          <button type="button" style={tabButtonStyle(subTab === 'prompts')} onClick={() => setSubTab('prompts')}>
            Prompts ({prompts.length})
          </button>
          <button type="button" style={tabButtonStyle(subTab === 'resources')} onClick={() => setSubTab('resources')}>
            Resources ({resources.length + resourceTemplates.length})
          </button>
          <button type="button" style={tabButtonStyle(subTab === 'config')} onClick={() => setSubTab('config')}>
            Client Setup &amp; Config
          </button>
        </div>
      </section>

      {/* SUBTAB 1: TOOLS PLAYGROUND */}
      {subTab === 'tools' && (
        <section className="ov-card" style={{ padding: '20px 24px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(240px, 300px) 1fr', gap: '20px', alignItems: 'start' }}>
            {/* Tool list */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div style={{ fontSize: '0.78rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--fdl-muted, #5e6e7c)', marginBottom: '4px' }}>
                Available Tools
              </div>
              {tools.map((t) => {
                const active = t.name === selectedToolName;
                return (
                  <button
                    key={t.name}
                    type="button"
                    onClick={() => handleSelectTool(t.name)}
                    style={{
                      textAlign: 'left',
                      padding: '10px 12px',
                      borderRadius: '6px',
                      border: active ? '1px solid var(--fdl-blue-700, #0759a5)' : '1px solid var(--fdl-line, #e2e8f0)',
                      background: active ? '#eff6ff' : 'var(--fdl-surface, #ffffff)',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: '0.86rem', color: active ? 'var(--fdl-blue-800, #004d80)' : 'var(--fdl-ink, #0f172a)', fontFamily: 'ui-monospace, monospace' }}>
                      {t.name}
                    </div>
                    <div style={{ display: 'flex', gap: '6px', marginTop: '4px', flexWrap: 'wrap' }}>
                      {t.annotations?.readOnlyHint && (
                        <span style={{ fontSize: '0.7rem', padding: '1px 6px', borderRadius: '4px', background: '#f1f5f9', color: '#334155' }}>
                          readOnly
                        </span>
                      )}
                      <span style={{ fontSize: '0.7rem', padding: '1px 6px', borderRadius: '4px', background: t.annotations?.openWorldHint ? '#fef3c7' : '#dcfce7', color: t.annotations?.openWorldHint ? '#92400e' : '#166534' }}>
                        {t.annotations?.openWorldHint ? 'external API' : 'local / Oracle DB'}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Tool runner */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', minWidth: 0 }}>
              {selectedTool && (
                <>
                  <div>
                    <h3 style={{ margin: '0 0 6px', fontSize: '1.05rem', fontFamily: 'ui-monospace, monospace' }}>
                      {selectedTool.name}
                    </h3>
                    <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--fdl-muted, #475569)', lineHeight: 1.5 }}>
                      {selectedTool.description}
                    </p>
                  </div>

                  <div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                      <label style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--fdl-ink, #1e293b)' }}>
                        Arguments (JSON)
                      </label>
                      <button
                        type="button"
                        className="btn-ghost"
                        style={{ padding: '4px 10px', fontSize: '0.78rem' }}
                        onClick={() => setToolArgsJson(JSON.stringify(TOOL_SAMPLE_ARGS[selectedTool.name] || {}, null, 2))}
                      >
                        Reset Example
                      </button>
                    </div>
                    <textarea
                      value={toolArgsJson}
                      onChange={(e) => setToolArgsJson(e.target.value)}
                      rows={8}
                      spellCheck={false}
                      style={{
                        width: '100%',
                        boxSizing: 'border-box',
                        padding: '10px 12px',
                        borderRadius: '6px',
                        border: '1px solid var(--fdl-line, #cbd5e1)',
                        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                        fontSize: '0.82rem',
                        lineHeight: 1.45,
                        background: '#f8fafc',
                      }}
                    />
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn-primary"
                      onClick={handleRunTool}
                      disabled={runningTool}
                      style={{ padding: '8px 18px' }}
                    >
                      {runningTool ? 'Running...' : 'Run Tool'}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => copyText('tool-curl', buildToolCurl())}
                    >
                      {copiedId === 'tool-curl' ? 'Copied cURL!' : 'Copy cURL'}
                    </button>
                    {toolMeta && (
                      <span
                        style={{
                          fontSize: '0.8rem',
                          fontWeight: 600,
                          color: toolMeta.isError ? '#b91c1c' : '#15803d',
                        }}
                      >
                        {toolMeta.isError ? 'Error' : 'OK'} · {toolMeta.elapsedMs} ms
                      </span>
                    )}
                  </div>

                  {toolOutput && (
                    <div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                        <span style={{ fontSize: '0.82rem', fontWeight: 700 }}>Response (structuredContent)</span>
                        <button
                          type="button"
                          className="btn-ghost"
                          style={{ padding: '3px 10px', fontSize: '0.76rem' }}
                          onClick={() => copyText('tool-out', toolOutput)}
                        >
                          {copiedId === 'tool-out' ? 'Copied!' : 'Copy JSON'}
                        </button>
                      </div>
                      <pre style={codeBoxStyle}>{toolOutput}</pre>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </section>
      )}

      {/* SUBTAB 2: PROMPTS */}
      {subTab === 'prompts' && (
        <section className="ov-card" style={{ padding: '20px 24px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(240px, 300px) 1fr', gap: '20px', alignItems: 'start' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div style={{ fontSize: '0.78rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--fdl-muted, #5e6e7c)', marginBottom: '4px' }}>
                Expert Regulatory Prompts
              </div>
              {prompts.map((p) => {
                const active = p.name === selectedPromptName;
                return (
                  <button
                    key={p.name}
                    type="button"
                    onClick={() => {
                      setSelectedPromptName(p.name);
                      setPromptPreview('');
                      if (p.name === 'class-safety-audit') {
                        setPromptArgs({ epc: 'Sodium-Glucose Cotransporter 2', safety_topic: 'ketoacidosis' });
                      } else if (p.name === 'structure-to-safety-profile') {
                        setPromptArgs({ structure: 'OC[C@H]1O[C@@H](c2ccc(Cl)c(Cc3ccc(O[C@H]4CCOC4)cc3)c2)[C@H](O)[C@@H](O)[C@@H]1O', threshold: '0.5' });
                      } else if (p.name === 'label-revision-review') {
                        setPromptArgs({ drug_name: 'Jardiance' });
                      } else if (p.name === 'generic-vs-rld-check') {
                        setPromptArgs({ drug_name: 'metformin' });
                      } else {
                        setPromptArgs({});
                      }
                    }}
                    style={{
                      textAlign: 'left',
                      padding: '10px 12px',
                      borderRadius: '6px',
                      border: active ? '1px solid var(--fdl-blue-700, #0759a5)' : '1px solid var(--fdl-line, #e2e8f0)',
                      background: active ? '#eff6ff' : 'var(--fdl-surface, #ffffff)',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: '0.86rem', fontFamily: 'ui-monospace, monospace' }}>/{p.name}</div>
                    <div style={{ fontSize: '0.76rem', color: 'var(--fdl-muted, #5e6e7c)', marginTop: '2px' }}>{p.title}</div>
                  </button>
                );
              })}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', minWidth: 0 }}>
              {selectedPrompt && (
                <>
                  <div>
                    <h3 style={{ margin: '0 0 6px', fontSize: '1.05rem' }}>{selectedPrompt.title || selectedPrompt.name}</h3>
                    <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--fdl-muted, #475569)', lineHeight: 1.5 }}>
                      {selectedPrompt.description}
                    </p>
                  </div>

                  {(selectedPrompt.arguments || []).map((arg) => (
                    <div key={arg.name} style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                      <label style={{ fontSize: '0.82rem', fontWeight: 700 }}>
                        {arg.name} {arg.required ? <span style={{ color: '#b91c1c' }}>*</span> : <span style={{ color: '#64748b', fontWeight: 400 }}>(optional)</span>}
                      </label>
                      <input
                        type="text"
                        value={promptArgs[arg.name] || ''}
                        onChange={(e) => setPromptArgs((prev) => ({ ...prev, [arg.name]: e.target.value }))}
                        placeholder={arg.description}
                        style={{
                          padding: '8px 10px',
                          borderRadius: '6px',
                          border: '1px solid var(--fdl-line, #cbd5e1)',
                          fontSize: '0.85rem',
                        }}
                      />
                    </div>
                  ))}

                  <div style={{ display: 'flex', gap: '10px' }}>
                    <button type="button" className="btn-primary" onClick={handlePreviewPrompt} disabled={runningPrompt}>
                      {runningPrompt ? 'Generating...' : 'Preview Prompt (prompts/get)'}
                    </button>
                    {promptPreview && (
                      <button type="button" className="btn-ghost" onClick={() => copyText('prompt-out', promptPreview)}>
                        {copiedId === 'prompt-out' ? 'Copied!' : 'Copy Prompt Text'}
                      </button>
                    )}
                  </div>

                  {promptPreview && <pre style={codeBoxStyle}>{promptPreview}</pre>}
                </>
              )}
            </div>
          </div>
        </section>
      )}

      {/* SUBTAB 3: RESOURCES */}
      {subTab === 'resources' && (
        <section className="ov-card" style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '12px' }}>
            {resources.map((r) => (
              <div key={r.uri} style={{ padding: '12px 14px', borderRadius: '6px', border: '1px solid var(--fdl-line, #e2e8f0)', background: '#f8fafc' }}>
                <div style={{ fontWeight: 700, fontSize: '0.85rem' }}>{r.name}</div>
                <div style={{ fontSize: '0.78rem', fontFamily: 'ui-monospace, monospace', color: 'var(--fdl-blue-700, #0759a5)', margin: '4px 0' }}>{r.uri}</div>
                <p style={{ margin: '0 0 8px', fontSize: '0.78rem', color: 'var(--fdl-muted, #475569)' }}>{r.description}</p>
                <button type="button" className="btn-ghost" style={{ padding: '4px 10px', fontSize: '0.78rem' }} onClick={() => handleReadResource(r.uri)}>
                  Read Resource
                </button>
              </div>
            ))}
            {resourceTemplates.map((t) => (
              <div key={t.uriTemplate} style={{ padding: '12px 14px', borderRadius: '6px', border: '1px solid var(--fdl-line, #e2e8f0)', background: '#ffffff' }}>
                <div style={{ fontWeight: 700, fontSize: '0.85rem' }}>{t.name}</div>
                <div style={{ fontSize: '0.76rem', fontFamily: 'ui-monospace, monospace', color: '#475569', margin: '4px 0' }}>{t.uriTemplate}</div>
                <p style={{ margin: 0, fontSize: '0.78rem', color: 'var(--fdl-muted, #475569)' }}>{t.description}</p>
              </div>
            ))}
          </div>

          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
            <input
              type="text"
              value={resourceUri}
              onChange={(e) => setResourceUri(e.target.value)}
              placeholder="fdalabel://catalog/stats"
              style={{
                flex: '1 1 320px',
                padding: '8px 12px',
                borderRadius: '6px',
                border: '1px solid var(--fdl-line, #cbd5e1)',
                fontFamily: 'ui-monospace, monospace',
                fontSize: '0.83rem',
              }}
            />
            <button type="button" className="btn-primary" onClick={() => handleReadResource()} disabled={readingResource}>
              {readingResource ? 'Reading...' : 'Read URI'}
            </button>
          </div>

          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            {SAMPLE_RESOURCE_URIS.map((u) => (
              <button
                key={u}
                type="button"
                className="btn-ghost"
                style={{ padding: '3px 9px', fontSize: '0.75rem', fontFamily: 'ui-monospace, monospace' }}
                onClick={() => handleReadResource(u)}
              >
                {u}
              </button>
            ))}
          </div>

          {resourceOutput && <pre style={codeBoxStyle}>{resourceOutput}</pre>}
        </section>
      )}

      {/* SUBTAB 4: CLIENT CONFIG */}
      {subTab === 'config' && (
        <section className="ov-card" style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: '10px' }}>
            <div>
              <div style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--fdl-muted, #5e6e7c)' }}>MCP Streamable HTTP Endpoint</div>
              <code style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--fdl-blue-800, #004d80)' }}>{mcpEndpointUrl}</code>
            </div>
            <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
              {apiKey ? (
                <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.82rem', cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={showKeyInSnippet}
                    onChange={(e) => setShowKeyInSnippet(e.target.checked)}
                  />
                  Show full API key
                </label>
              ) : (
                onGenerateApiKey && (
                  <button type="button" className="btn-primary" onClick={onGenerateApiKey} disabled={generatingKey}>
                    {generatingKey ? 'Generating...' : 'Generate API Key'}
                  </button>
                )
              )}
            </div>
          </div>

          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            {(
              [
                ['cursor', 'Cursor'],
                ['claude', 'Claude Desktop'],
                ['antigravity', 'Antigravity'],
                ['vscode', 'VS Code'],
                ['curl', 'cURL'],
              ] as [ClientKind, string][]
            ).map(([k, label]) => (
              <button key={k} type="button" style={tabButtonStyle(clientKind === k)} onClick={() => setClientKind(k)}>
                {label}
              </button>
            ))}
          </div>

          <div style={{ position: 'relative' }}>
            <pre style={codeBoxStyle}>{buildConfigSnippet(clientKind, false)}</pre>
            <button
              type="button"
              className="btn-primary"
              style={{ position: 'absolute', top: '10px', right: '10px', padding: '5px 12px', fontSize: '0.78rem' }}
              onClick={() => copyText('cfg', buildConfigSnippet(clientKind, true))}
            >
              {copiedId === 'cfg' ? 'Copied!' : apiKey ? 'Copy with API Key' : 'Copy Config'}
            </button>
          </div>

          {instructions && (
            <div style={{ padding: '12px 14px', borderRadius: '6px', background: '#f8fafc', border: '1px solid var(--fdl-line, #e2e8f0)' }}>
              <div style={{ fontSize: '0.78rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--fdl-muted, #5e6e7c)', marginBottom: '6px' }}>
                Server Instructions (Sent on Initialize)
              </div>
              <pre style={{ margin: 0, fontSize: '0.8rem', whiteSpace: 'pre-wrap', fontFamily: 'inherit', color: 'var(--fdl-ink, #1e293b)', lineHeight: 1.5 }}>
                {instructions}
              </pre>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
