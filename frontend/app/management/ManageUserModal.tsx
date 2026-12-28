'use client';

import { useState } from 'react';
import { formatUserDate, type AdminApiKey, type User } from './types';

interface ManageUserModalProps {
  user: User;
  isAdmin: boolean;
  aiModels?: Array<{ id: string; name: string }>;
  apiKeyInfo?: AdminApiKey;
  actionInProgressUserId: number | null;
  onClose: () => void;
  onChangePassword: (userId: number, password: string) => Promise<boolean>;
  onToggleActive: (userId: number, isActive: boolean) => Promise<void>;
  onDeleteUser: (userId: number) => Promise<void>;
  onSaveUserModel: (userId: number, provider: string) => Promise<{ ok: boolean; error?: string }>;
  onToggleCommentPermission: (userId: number, canComment: boolean) => Promise<void>;
  onAdminGenerateKey: (userId: number, username: string) => Promise<void>;
  onAdminRevokeKey: (userId: number, username: string) => Promise<void>;
}

const LEGACY_MODEL_MAP: Record<string, string> = {
  vllm: 'local-1',
  llama: 'local-1',
  'llama-4': 'local-1',
  muse: 'local-2',
};

export function ManageUserModal({
  user,
  isAdmin,
  aiModels,
  apiKeyInfo,
  actionInProgressUserId,
  onClose,
  onChangePassword,
  onToggleActive,
  onDeleteUser,
  onSaveUserModel,
  onToggleCommentPermission,
  onAdminGenerateKey,
  onAdminRevokeKey,
}: ManageUserModalProps) {
  const [editPassword, setEditPassword] = useState('');
  const [selectedModel, setSelectedModel] = useState(
    LEGACY_MODEL_MAP[user.ai_provider] || user.ai_provider || '',
  );
  const [savingModel, setSavingModel] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [isKeyRevealed, setIsKeyRevealed] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);

  const busyKey = actionInProgressUserId === user.id;

  const saveModel = async (): Promise<boolean> => {
    setSavingModel(true);
    setModelError(null);
    const result = await onSaveUserModel(user.id, selectedModel);
    if (!result.ok) {
      setModelError(result.error || 'Failed to update user LLM model');
    }
    setSavingModel(false);
    return result.ok;
  };

  const handleDone = async () => {
    if (savingModel) return;
    if (isAdmin && user.is_active !== false && selectedModel !== (user.ai_provider || '')) {
      const ok = await saveModel();
      if (!ok) return;
    }
    onClose();
  };

  const handleCopyKey = (key: string) => {
    navigator.clipboard.writeText(key);
    setCopiedKey(true);
    setTimeout(() => setCopiedKey(false), 2000);
  };

  return (
    <div className="modal-overlay" onClick={() => { if (!savingModel) onClose(); }}>
      <div
        className="modal-content"
        onClick={e => e.stopPropagation()}
        style={{
          maxWidth: '780px',
          width: '94%',
          maxHeight: '90vh',
          display: 'flex',
          flexDirection: 'column',
          padding: 0,
          borderRadius: '4px',
          background: 'white',
          overflow: 'hidden',
        }}
      >
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.9rem 1.35rem', borderBottom: '1px solid var(--fdl-line)', flexShrink: 0 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', flexWrap: 'wrap' }}>
            <h3 style={{ margin: 0, fontSize: '1.08rem', color: 'var(--fdl-ink)', fontWeight: 800 }}>
              {user.display_name || user.username}
            </h3>
            <span style={{ fontSize: '0.78rem', color: 'var(--fdl-canvas0)' }}>
              <strong style={{ textTransform: 'capitalize' }}>{user.role || (user.is_admin ? 'Admin' : 'User')}</strong>
              {' · '}
              Joined {formatUserDate(user.created_at) || '—'}
            </span>
          </div>
          <button
            onClick={onClose}
            disabled={savingModel}
            style={{ background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1.1rem', color: 'var(--fdl-muted)', padding: '2px 6px' }}
            title="Close"
          >
            ✕
          </button>
        </div>

        {/* Two-Column Body */}
        <div style={{
          flex: 1,
          overflowY: 'auto',
          padding: '1.1rem 1.35rem',
          display: 'grid',
          gridTemplateColumns: isAdmin ? 'repeat(auto-fit, minmax(290px, 1fr))' : '1fr',
          gap: '1rem',
          alignItems: 'start',
        }}>
          {/* Left Column: Profile + Security + Account Status */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
            <div style={{ background: 'var(--fdl-canvas)', padding: '0.8rem 0.9rem', border: '1px solid var(--fdl-line)', borderRadius: '2px', overflowWrap: 'anywhere' }}>
              <div style={{ fontWeight: 700, fontSize: '0.78rem', textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--fdl-canvas0)', marginBottom: '0.5rem' }}>
                Account Details
              </div>
              <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: '76px 1fr', gap: '5px 8px', fontSize: '0.82rem' }}>
                <dt style={{ color: 'var(--fdl-canvas0)', fontWeight: 600 }}>Name</dt><dd style={{ margin: 0, fontWeight: 600 }}>{user.display_name || user.username}</dd>
                <dt style={{ color: 'var(--fdl-canvas0)', fontWeight: 600 }}>Username</dt><dd style={{ margin: 0 }}>{user.username}</dd>
                <dt style={{ color: 'var(--fdl-canvas0)', fontWeight: 600 }}>Email</dt><dd style={{ margin: 0 }}>{user.email || '—'}</dd>
                <dt style={{ color: 'var(--fdl-canvas0)', fontWeight: 600 }}>Office</dt><dd style={{ margin: 0 }}>{user.office || '—'}</dd>
              </dl>
            </div>

            {user.is_sso ? (
              <div style={{ background: 'var(--fdl-canvas)', padding: '0.7rem 0.9rem', border: '1px solid var(--fdl-line)', borderRadius: '2px', fontSize: '0.78rem', color: 'var(--fdl-canvas0)' }}>
                SSO account details and password are managed by your identity provider.
              </div>
            ) : (
              <div style={{ background: 'var(--fdl-canvas)', padding: '0.8rem 0.9rem', borderRadius: '2px', border: '1px solid var(--fdl-line)' }}>
                <div style={{ fontWeight: 700, fontSize: '0.8rem', color: 'var(--fdl-ink)', marginBottom: '0.45rem' }}>
                  Reset Password
                </div>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <input
                    type="password"
                    placeholder="New password"
                    value={editPassword}
                    onChange={e => setEditPassword(e.target.value)}
                    className="mgmt-input"
                    style={{ flex: 1, minWidth: 0 }}
                    disabled={user.is_active === false}
                  />
                  <button
                    onClick={async () => {
                      const ok = await onChangePassword(user.id, editPassword);
                      if (ok) setEditPassword('');
                    }}
                    className="btn-primary"
                    style={{ padding: '5px 12px', fontSize: '0.78rem' }}
                    disabled={!editPassword || user.is_active === false}
                  >
                    Save
                  </button>
                </div>
              </div>
            )}

            {isAdmin && (
              <div style={{ paddingTop: '0.25rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                {user.is_active !== false ? (
                  <button
                    onClick={async () => { await onToggleActive(user.id, false); onClose(); }}
                    className="btn-ghost"
                    style={{ padding: '5px 10px', fontSize: '0.76rem', color: 'var(--fdl-amber)', borderColor: 'var(--fdl-amber)', backgroundColor: 'var(--fdl-amber-050)' }}
                  >
                    Deactivate Account
                  </button>
                ) : (
                  <button
                    onClick={async () => { await onToggleActive(user.id, true); onClose(); }}
                    className="btn-ghost"
                    style={{ padding: '5px 10px', fontSize: '0.76rem', color: 'var(--fdl-green)', borderColor: 'var(--fdl-green)', backgroundColor: 'var(--fdl-green-050)' }}
                  >
                    Reactivate Account
                  </button>
                )}

                <button
                  onClick={async () => { await onDeleteUser(user.id); onClose(); }}
                  className="btn-danger-ghost"
                  style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                >
                  Delete User
                </button>
              </div>
            )}
          </div>

          {/* Right Column (Admin Only): AI Model + Comments + REST API Key */}
          {isAdmin && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div style={{ background: 'var(--fdl-canvas)', padding: '0.8rem 0.9rem', borderRadius: '2px', border: '1px solid var(--fdl-line)' }}>
                <div style={{ fontWeight: 700, fontSize: '0.8rem', color: 'var(--fdl-ink)', marginBottom: '0.45rem' }}>
                  Assigned Model Provider
                </div>
                <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                  <select
                    value={selectedModel}
                    onChange={e => { setSelectedModel(e.target.value); setModelError(null); }}
                    className="mgmt-select"
                    style={{ flex: 1, minWidth: 0 }}
                    disabled={savingModel || user.is_active === false}
                  >
                    <option value="">Follow system default</option>
                    {aiModels?.map(model => <option key={model.id} value={model.id}>{model.name}</option>)}
                  </select>
                  <button
                    onClick={saveModel}
                    className="btn-primary"
                    style={{ padding: '5px 12px', fontSize: '0.78rem' }}
                    disabled={savingModel || user.is_active === false}
                  >
                    {savingModel ? 'Saving…' : 'Save'}
                  </button>
                </div>
                {modelError && <p role="alert" style={{ color: 'var(--fdl-red)', margin: '0.4rem 0 0', fontSize: '0.78rem' }}>{modelError}</p>}
              </div>

              <div style={{ background: 'var(--fdl-canvas)', padding: '0.75rem 0.9rem', borderRadius: '2px', border: '1px solid var(--fdl-line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.8rem', color: 'var(--fdl-ink)' }}>Comments &amp; LLM Notes</div>
                  <div style={{ fontSize: '0.73rem', color: 'var(--fdl-canvas0)' }}>Compare notes &amp; label highlights</div>
                </div>
                <button
                  type="button"
                  onClick={() => onToggleCommentPermission(user.id, !(user.can_comment !== false))}
                  className="btn-ghost"
                  style={{
                    padding: '4px 10px',
                    fontSize: '0.76rem',
                    fontWeight: 700,
                    borderRadius: '2px',
                    color: user.can_comment !== false ? '#15803d' : '#b91c1c',
                    backgroundColor: user.can_comment !== false ? '#dcfce7' : '#fee2e2',
                    borderColor: user.can_comment !== false ? '#86efac' : '#fca5a5',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {user.can_comment !== false ? '✓ Enabled' : '✕ Disabled'}
                </button>
              </div>

              <div style={{ background: 'var(--fdl-canvas)', padding: '0.8rem 0.9rem', borderRadius: '2px', border: '1px solid var(--fdl-line)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.45rem' }}>
                  <div style={{ fontWeight: 700, fontSize: '0.8rem', color: 'var(--fdl-ink)' }}>REST API Key</div>
                  {apiKeyInfo?.last_used_at && (
                    <span style={{ fontSize: '0.71rem', color: 'var(--fdl-canvas0)' }}>
                      Used {new Date(apiKeyInfo.last_used_at).toLocaleDateString()}
                    </span>
                  )}
                </div>
                {apiKeyInfo?.has_api_key && apiKeyInfo.api_key ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
                    <div style={{ display: 'flex', gap: '5px', alignItems: 'center' }}>
                      <code style={{ flex: 1, minWidth: 0, background: 'white', border: '1px solid var(--fdl-line)', padding: '5px 7px', borderRadius: '2px', fontSize: '0.75rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {isKeyRevealed ? apiKeyInfo.api_key : apiKeyInfo.api_key_masked}
                      </code>
                      <button type="button" className="btn-ghost" style={{ padding: '4px 8px', fontSize: '0.73rem' }} onClick={() => setIsKeyRevealed(v => !v)}>
                        {isKeyRevealed ? 'Hide' : 'Show'}
                      </button>
                      <button type="button" className="btn-ghost" style={{ padding: '4px 8px', fontSize: '0.73rem' }} onClick={() => handleCopyKey(apiKeyInfo.api_key!)}>
                        {copiedKey ? 'Copied!' : 'Copy'}
                      </button>
                    </div>
                    <div style={{ display: 'flex', gap: '6px' }}>
                      <button type="button" className="btn-ghost" disabled={busyKey} style={{ padding: '4px 10px', fontSize: '0.74rem' }} onClick={() => onAdminGenerateKey(user.id, user.username)}>
                        {busyKey ? 'Working…' : 'Rotate Key'}
                      </button>
                      <button type="button" className="btn-ghost" disabled={busyKey} style={{ padding: '4px 10px', fontSize: '0.74rem', color: 'var(--fdl-red)', borderColor: 'var(--fdl-red)' }} onClick={() => onAdminRevokeKey(user.id, user.username)}>
                        Revoke Key
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                    <span style={{ fontSize: '0.76rem', color: 'var(--fdl-muted)' }}>No API key issued.</span>
                    <button type="button" className="btn-primary" disabled={busyKey} style={{ padding: '4px 12px', fontSize: '0.75rem' }} onClick={() => onAdminGenerateKey(user.id, user.username)}>
                      {busyKey ? 'Generating…' : 'Generate Key'}
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div style={{ display: 'flex', justifyContent: 'flex-end', padding: '0.75rem 1.35rem', borderTop: '1px solid var(--fdl-line)', background: 'var(--fdl-canvas)', flexShrink: 0 }}>
          <button onClick={handleDone} disabled={savingModel} className="btn-primary" style={{ minWidth: '90px', padding: '6px 16px', fontSize: '0.82rem' }}>
            {savingModel ? 'Saving...' : 'Done'}
          </button>
        </div>
      </div>
    </div>
  );
}
