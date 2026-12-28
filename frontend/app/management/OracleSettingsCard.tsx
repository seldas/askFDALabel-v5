'use client';

import { useEffect, useState } from 'react';
import type { OracleFormState, OracleTestResult } from './types';

export function useOracleSettings(enabled: boolean) {
  const [oracleForm, setOracleForm] = useState<OracleFormState>({
    oracle_db_env: 'tst',
    host: '',
    port: '',
    service: '',
    user: '',
    password: '',
  });
  const [oraclePresets, setOraclePresets] = useState<Record<string, any> | null>(null);
  const [oracleLoaded, setOracleLoaded] = useState(false);
  const [showOracleSettings, setShowOracleSettings] = useState(false);
  const [showOraclePassword, setShowOraclePassword] = useState(false);
  const [savingOracle, setSavingOracle] = useState(false);
  const [testingOracle, setTestingOracle] = useState(false);
  const [oracleTestResult, setOracleTestResult] = useState<OracleTestResult | null>(null);

  useEffect(() => {
    if (!enabled || oracleLoaded) return;
    (async () => {
      try {
        const res = await fetch('/api/dashboard/admin/oracle-settings');
        const data = await res.json();
        if (data.success) {
          setOracleForm({
            oracle_db_env: data.settings.oracle_db_env || 'tst',
            host: data.settings.host || '',
            port: data.settings.port || '',
            service: data.settings.service || '',
            user: data.settings.user || '',
            password: data.settings.password || '',
          });
          setOraclePresets(data.presets || null);
        }
      } catch (e) {
        console.error('Failed to load Oracle settings', e);
      }
      setOracleLoaded(true);
    })();
  }, [enabled, oracleLoaded]);

  const applyOraclePreset = (env: 'dev' | 'tst') => {
    const preset = oraclePresets?.[env];
    if (!preset) return;
    setOracleForm(prev => ({
      ...prev,
      oracle_db_env: env,
      host: preset.host || '',
      port: preset.port || '',
      service: preset.service || '',
      user: preset.user || prev.user,
      password: preset.password || prev.password,
    }));
    setOracleTestResult(null);
  };

  const handleTestOracle = async () => {
    setTestingOracle(true);
    setOracleTestResult(null);
    try {
      const res = await fetch('/api/dashboard/admin/oracle-test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(oracleForm),
      });
      const data = await res.json();
      setOracleTestResult({
        success: !!data.success,
        message: data.message || data.error || 'No response',
        elapsed_ms: data.elapsed_ms,
      });
    } catch (e: any) {
      setOracleTestResult({ success: false, message: e?.message || 'Request failed' });
    }
    setTestingOracle(false);
  };

  const handleSaveOracle = async () => {
    setSavingOracle(true);
    try {
      const res = await fetch('/api/dashboard/admin/oracle-settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(oracleForm),
      });
      const data = await res.json();
      if (data.success) {
        alert('Oracle connection settings saved.');
      } else {
        alert(data.error || 'Failed to save Oracle settings');
      }
    } catch (e) {
      console.error(e);
      alert('Error saving Oracle settings');
    }
    setSavingOracle(false);
  };

  return {
    oracleForm,
    setOracleForm,
    oraclePresets,
    showOracleSettings,
    setShowOracleSettings,
    showOraclePassword,
    setShowOraclePassword,
    savingOracle,
    testingOracle,
    oracleTestResult,
    applyOraclePreset,
    handleTestOracle,
    handleSaveOracle,
  };
}

interface OracleToolbarProps {
  oracle: ReturnType<typeof useOracleSettings>;
}

export function OracleStatusToolbar({ oracle }: OracleToolbarProps) {
  const { oracleForm, oracleTestResult, testingOracle, showOracleSettings, setShowOracleSettings, handleTestOracle } = oracle;
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
      <span style={{ fontSize: '0.74rem', color: 'var(--fdl-canvas0)', fontWeight: 600 }}>
        Oracle ({(oracleForm.oracle_db_env || 'tst').toUpperCase()})
      </span>
      {oracleTestResult && (
        <span style={{
          display: 'inline-flex', alignItems: 'center', gap: '5px',
          fontSize: '0.73rem', fontWeight: 600, padding: '2px 8px', borderRadius: '999px',
          background: oracleTestResult.success ? '#f0fdf4' : '#fef2f2',
          color: oracleTestResult.success ? '#15803d' : '#b91c1c',
          border: `1px solid ${oracleTestResult.success ? '#bbf7d0' : '#fecaca'}`,
        }}>
          <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: oracleTestResult.success ? '#16a34a' : '#dc2626' }} />
          {oracleTestResult.success
            ? `Connected${oracleTestResult.elapsed_ms != null ? ` (${oracleTestResult.elapsed_ms} ms)` : ''}`
            : oracleTestResult.message}
        </span>
      )}
      <button type="button" onClick={handleTestOracle} className="btn-ghost" disabled={testingOracle} style={{ padding: '4px 10px', fontSize: '0.74rem', background: 'white' }}>
        {testingOracle ? 'Testing…' : 'Test Oracle'}
      </button>
      <button type="button" onClick={() => setShowOracleSettings(v => !v)} className="btn-ghost" style={{ padding: '4px 10px', fontSize: '0.74rem', background: 'white' }}>
        {showOracleSettings ? 'Close Settings' : 'Configure'}
      </button>
    </div>
  );
}

export function OracleSettingsDrawer({ oracle }: OracleToolbarProps) {
  const {
    oracleForm, setOracleForm, oraclePresets,
    showOraclePassword, setShowOraclePassword,
    savingOracle, applyOraclePreset, handleSaveOracle,
  } = oracle;

  return (
    <div style={{ padding: '14px 16px', background: '#f8fafc', borderBottom: '1px solid var(--fdl-line)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '10px', flexWrap: 'wrap' }}>
        <span style={{ fontSize: '0.76rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>Environment Preset:</span>
        <button type="button" onClick={() => applyOraclePreset('dev')} disabled={!oraclePresets} className={oracleForm.oracle_db_env === 'dev' ? 'btn-primary' : 'btn-ghost'} style={{ padding: '4px 12px', fontSize: '0.74rem' }}>DEV</button>
        <button type="button" onClick={() => applyOraclePreset('tst')} disabled={!oraclePresets} className={oracleForm.oracle_db_env === 'tst' ? 'btn-primary' : 'btn-ghost'} style={{ padding: '4px 12px', fontSize: '0.74rem' }}>TST</button>
      </div>
      <div className="mgmt-form" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: '10px', marginBottom: '10px' }}>
        <label style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.72rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
          Host / URL
          <input className="mgmt-input" value={oracleForm.host} onChange={e => setOracleForm({ ...oracleForm, host: e.target.value })} placeholder="ncsvmlbldbtst2.fda.gov" />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.72rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
          Port
          <input className="mgmt-input" value={oracleForm.port} onChange={e => setOracleForm({ ...oracleForm, port: e.target.value })} placeholder="1521" />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.72rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
          SID / Service
          <input className="mgmt-input" value={oracleForm.service} onChange={e => setOracleForm({ ...oracleForm, service: e.target.value })} placeholder="lbltst2" />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.72rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
          User
          <input className="mgmt-input" value={oracleForm.user} onChange={e => setOracleForm({ ...oracleForm, user: e.target.value })} autoComplete="off" />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.72rem', fontWeight: 700, color: 'var(--fdl-ink-soft)' }}>
          Password
          <span style={{ display: 'flex', gap: '4px', alignItems: 'center' }}>
            <input className="mgmt-input" type={showOraclePassword ? 'text' : 'password'} value={oracleForm.password} onChange={e => setOracleForm({ ...oracleForm, password: e.target.value })} autoComplete="new-password" />
            <button type="button" onClick={() => setShowOraclePassword(v => !v)} className="btn-ghost" style={{ padding: '5px 8px', fontSize: '0.72rem', whiteSpace: 'nowrap' }}>{showOraclePassword ? 'Hide' : 'Show'}</button>
          </span>
        </label>
      </div>
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <button type="button" onClick={handleSaveOracle} className="btn-primary" disabled={savingOracle} style={{ padding: '6px 14px', fontSize: '0.78rem' }}>
          {savingOracle ? 'Saving…' : 'Save Oracle Settings'}
        </button>
      </div>
    </div>
  );
}
