'use client';

import { useCallback, useEffect, useState } from 'react';
import { ManageUserModal } from './ManageUserModal';
import { formatUserDate, type AdminApiKey, type User } from './types';

interface UsersManagementPanelProps {
  session: any;
  onRefreshSession: () => Promise<void> | void;
}

const USERS_PER_PAGE = 25;

export function UsersManagementPanel({ session, onRefreshSession }: UsersManagementPanelProps) {
  const [users, setUsers] = useState<User[]>([]);
  const [adminApiKeys, setAdminApiKeys] = useState<AdminApiKey[]>([]);
  const [actionInProgressUserId, setActionInProgressUserId] = useState<number | null>(null);
  const [managingUser, setManagingUser] = useState<User | null>(null);

  // Filters & Pagination
  const [userSearch, setUserSearch] = useState('');
  const [userRoleFilter, setUserRoleFilter] = useState<'all' | 'user' | 'developer' | 'admin'>('all');
  const [userKeyFilter, setUserKeyFilter] = useState<'all' | 'has_key' | 'no_key'>('all');
  const [hideDeactivated, setHideDeactivated] = useState(true);
  const [userSortBy, setUserSortBy] = useState<
    'last_login_desc' | 'last_login_asc' | 'created_at_desc' | 'created_at_asc' | 'username_asc'
  >('last_login_desc');
  const [userPage, setUserPage] = useState(1);

  // Create User form
  const [showCreateUser, setShowCreateUser] = useState(false);
  const [newUsername, setNewUsername] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<'user' | 'developer' | 'admin'>('user');

  const fetchUsers = useCallback(async () => {
    try {
      const res = await fetch('/api/dashboard/admin/users');
      const data = await res.json();
      if (data.success) setUsers(data.users);
    } catch (err) {
      console.error('Failed to fetch users', err);
    }
  }, []);

  const fetchAdminApiKeys = useCallback(async () => {
    try {
      const res = await fetch('/api/dashboard/admin/api_keys');
      const data = await res.json();
      if (data.success) setAdminApiKeys(data.keys || []);
    } catch (err) {
      console.error('Failed to fetch admin API keys', err);
    }
  }, []);

  useEffect(() => {
    if (!session?.is_authenticated) return;
    if (session.is_admin) {
      fetchUsers();
      fetchAdminApiKeys();
    } else {
      setUsers([{
        id: session.id || 0,
        username: session.username || 'Unknown',
        display_name: session.display_name,
        is_admin: false,
        role: 'user',
        ai_provider: session.ai_provider || 'elsa',
        is_active: true,
        created_at: new Date().toISOString(),
      }]);
    }
  }, [session, fetchUsers, fetchAdminApiKeys]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await fetch('/api/dashboard/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: newUsername, password: newPassword, role: newRole }),
      });
      const data = await res.json();
      if (data.success) {
        setNewUsername('');
        setNewPassword('');
        setNewRole('user');
        setShowCreateUser(false);
        fetchUsers();
      } else {
        alert(data.error || 'Failed to create user');
      }
    } catch (err) {
      console.error('Create user error', err);
    }
  };

  const handleUpdateRole = async (userId: number, role: string) => {
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success !== false) fetchUsers();
      else alert(data.error || 'Could not update role.');
    } catch (err) {
      console.error('Update role error', err);
    }
  };

  const handleToggleActive = async (userId: number, isActive: boolean) => {
    if (!confirm(`Are you sure you want to ${isActive ? 'reactivate' : 'deactivate'} this user?`)) return;
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: isActive }),
      });
      if (res.ok) fetchUsers();
    } catch (err) {
      console.error('Toggle active error', err);
    }
  };

  const handleToggleCommentPermission = async (userId: number, canComment: boolean) => {
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ can_comment: canComment }),
      });
      if (res.ok) {
        setUsers(prev => prev.map(u => u.id === userId ? { ...u, can_comment: canComment } : u));
        setManagingUser(prev => prev?.id === userId ? { ...prev, can_comment: canComment } : prev);
      } else {
        const data = await res.json().catch(() => ({}));
        alert(data.error || 'Failed to update comment permission.');
      }
    } catch (err) {
      console.error('Toggle comment permission error', err);
    }
  };

  const handleChangePassword = async (userId: number, password: string): Promise<boolean> => {
    if (!password) return false;
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
      });
      if (res.ok) {
        alert('Password updated successfully');
        return true;
      }
    } catch (err) {
      console.error('Change password error', err);
    }
    return false;
  };

  const handleDeleteUser = async (userId: number) => {
    if (!confirm('Are you sure you want to delete this user?')) return;
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, { method: 'DELETE' });
      if (res.ok) fetchUsers();
      else {
        const data = await res.json();
        alert(data.error || 'Failed to delete user');
      }
    } catch (err) {
      console.error('Delete user error', err);
    }
  };

  const handleSaveUserModel = async (userId: number, provider: string) => {
    try {
      const res = await fetch(`/api/dashboard/admin/users/${userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ai_provider: provider }),
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        return { ok: false, error: data.error || 'Failed to update user LLM model' };
      }
      setUsers(prev => prev.map(u => u.id === userId ? { ...u, ai_provider: provider } : u));
      setManagingUser(prev => prev?.id === userId ? { ...prev, ai_provider: provider } : prev);
      if (userId === session?.id) await onRefreshSession();
      return { ok: true };
    } catch (err) {
      console.error('Update user AI model error', err);
      return { ok: false, error: 'Error updating user LLM model. Please try again.' };
    }
  };

  const handleAdminGenerateKey = async (userId: number, username: string) => {
    if (!window.confirm(`Generate or rotate API key for user "${username}"? Any existing key will be invalidated immediately.`)) return;
    setActionInProgressUserId(userId);
    try {
      const res = await fetch(`/api/dashboard/admin/api_keys/${userId}/generate`, { method: 'POST' });
      const data = await res.json();
      if (data.success) fetchAdminApiKeys();
      else alert(data.error || 'Failed to generate API key');
    } catch (err) {
      console.error('Error generating API key', err);
      alert('Error generating API key');
    } finally {
      setActionInProgressUserId(null);
    }
  };

  const handleAdminRevokeKey = async (userId: number, username: string) => {
    if (!window.confirm(`Are you sure you want to revoke the API key for user "${username}"? Their REST API calls will fail immediately.`)) return;
    setActionInProgressUserId(userId);
    try {
      const res = await fetch(`/api/dashboard/admin/api_keys/${userId}`, { method: 'DELETE' });
      const data = await res.json();
      if (data.success) fetchAdminApiKeys();
      else alert(data.error || 'Failed to revoke API key');
    } catch (err) {
      console.error('Error revoking API key', err);
      alert('Error revoking API key');
    } finally {
      setActionInProgressUserId(null);
    }
  };

  // Filtered & sorted list (Admin view)
  const filtered = users
    .filter(u => {
      if (userSearch.trim()) {
        const q = userSearch.toLowerCase();
        if (![u.display_name, u.username, u.email, u.office].some(v => v?.toLowerCase().includes(q))) return false;
      }
      if (userRoleFilter !== 'all') {
        const r = u.role ?? (u.is_admin ? 'admin' : 'user');
        if (r !== userRoleFilter) return false;
      }
      if (hideDeactivated && u.is_active === false) return false;
      if (userKeyFilter !== 'all') {
        const hasKey = Boolean(adminApiKeys.find(k => k.user_id === u.id)?.has_api_key);
        if (userKeyFilter === 'has_key' && !hasKey) return false;
        if (userKeyFilter === 'no_key' && hasKey) return false;
      }
      return true;
    })
    .sort((a, b) => {
      if (userSortBy === 'username_asc') return (a.display_name || a.username).localeCompare(b.display_name || b.username);
      if (userSortBy === 'created_at_desc') return (b.created_at || '').localeCompare(a.created_at || '');
      if (userSortBy === 'created_at_asc') return (a.created_at || '').localeCompare(b.created_at || '');
      if (userSortBy === 'last_login_asc') {
        if (!a.last_login && !b.last_login) return 0;
        if (!a.last_login) return 1;
        if (!b.last_login) return -1;
        return a.last_login.localeCompare(b.last_login);
      }
      if (!a.last_login && !b.last_login) return (b.created_at || '').localeCompare(a.created_at || '');
      if (!a.last_login) return 1;
      if (!b.last_login) return -1;
      return b.last_login.localeCompare(a.last_login);
    });

  const totalPages = Math.max(1, Math.ceil(filtered.length / USERS_PER_PAGE));
  const safePage = Math.min(userPage, totalPages);
  const paged = filtered.slice((safePage - 1) * USERS_PER_PAGE, safePage * USERS_PER_PAGE);

  const me = users[0];
  const roleLabel = session?.role || (session?.is_admin ? 'admin' : 'user');
  const activeCount = users.filter(u => u.is_active !== false).length;
  const adminCount = users.filter(u => (u.role ?? (u.is_admin ? 'admin' : 'user')) === 'admin').length;
  const devCount = users.filter(u => (u.role ?? (u.is_admin ? 'admin' : 'user')) === 'developer').length;
  const keyCount = adminApiKeys.filter(k => k.has_api_key).length;

  return (
    <>
      <section className="mgmt-card">
        {!session?.is_admin ? (
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '10px' }}>
              <div>
                <h2 className="section-title" style={{ margin: 0 }}>My Account</h2>
                <p style={{ margin: '4px 0 0', fontSize: '0.85rem', color: 'var(--fdl-canvas0)' }}>
                  Manage your profile details, default AI model, and account security.
                </p>
              </div>
              {me && (
                <button type="button" className="btn-ghost" onClick={() => setManagingUser(me)}>
                  Account Settings
                </button>
              )}
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', background: 'var(--fdl-canvas)', padding: '1.15rem', border: '1px solid var(--fdl-line)', borderRadius: '2px' }}>
              {[
                { label: 'Name', value: session?.display_name || session?.username || '—', bold: true },
                { label: 'Username', value: session?.username || '—', bold: false },
              ].map((item) => (
                <div key={item.label}>
                  <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', fontWeight: 700, color: 'var(--fdl-canvas0)' }}>{item.label}</div>
                  <div style={{ fontSize: item.bold ? '0.95rem' : '0.92rem', fontWeight: item.bold ? 700 : 400, color: item.bold ? 'var(--fdl-ink)' : 'var(--fdl-ink-soft)', marginTop: '3px' }}>{item.value}</div>
                </div>
              ))}
              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', fontWeight: 700, color: 'var(--fdl-canvas0)' }}>Role</div>
                <div style={{ marginTop: '4px' }}>
                  <span style={{ fontSize: '0.76rem', fontWeight: 700, textTransform: 'capitalize', background: 'white', border: '1px solid var(--fdl-line)', padding: '2px 8px', borderRadius: '2px', color: 'var(--fdl-ink)' }}>
                    {roleLabel}
                  </span>
                </div>
              </div>
              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', fontWeight: 700, color: 'var(--fdl-canvas0)' }}>Comments &amp; Notes</div>
                <div style={{ marginTop: '4px' }}>
                  <span style={{
                    fontSize: '0.75rem', fontWeight: 700, padding: '2px 8px', borderRadius: '2px',
                    color: me?.can_comment !== false ? '#15803d' : '#b91c1c',
                    background: me?.can_comment !== false ? '#f0fdf4' : '#fef2f2',
                    border: `1px solid ${me?.can_comment !== false ? '#bbf7d0' : '#fecaca'}`,
                  }}>
                    {me?.can_comment !== false ? 'Enabled' : 'Disabled'}
                  </span>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap', marginBottom: '1rem' }}>
              <div>
                <h2 className="section-title" style={{ margin: 0 }}>User Management</h2>
                <div style={{ fontSize: '0.8rem', color: 'var(--fdl-canvas0)', marginTop: '4px' }}>
                  Total: <strong>{users.length}</strong> · Active: <strong>{activeCount}</strong> · Admins: <strong>{adminCount}</strong> · Developers: <strong>{devCount}</strong> · With API Key: <strong>{keyCount}</strong>
                </div>
              </div>
              <button type="button" className={showCreateUser ? 'btn-ghost' : 'btn-primary'} onClick={() => setShowCreateUser(v => !v)} style={{ padding: '6px 14px', fontSize: '0.82rem' }}>
                {showCreateUser ? 'Cancel' : '+ Add User'}
              </button>
            </div>

            {showCreateUser && (
              <form onSubmit={handleCreateUser} className="mgmt-form" style={{ background: 'var(--fdl-canvas)', padding: '0.9rem', border: '1px solid var(--fdl-line)', borderRadius: '2px', marginBottom: '1rem' }}>
                <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
                  <input type="text" placeholder="Username" value={newUsername} onChange={e => setNewUsername(e.target.value)} className="mgmt-input" style={{ flex: '1 1 160px' }} required />
                  <input type="password" placeholder="Password" value={newPassword} onChange={e => setNewPassword(e.target.value)} className="mgmt-input" style={{ flex: '1 1 160px' }} required />
                  <select value={newRole} onChange={e => setNewRole(e.target.value as 'user' | 'developer' | 'admin')} className="mgmt-select" title="Developer is User plus the labeling-database switch">
                    <option value="user">User</option>
                    <option value="developer">Developer</option>
                    <option value="admin">Admin</option>
                  </select>
                  <button type="submit" className="btn-primary" style={{ padding: '7px 16px' }}>Create</button>
                </div>
              </form>
            )}

            <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap', marginBottom: '1rem' }}>
              <div style={{ flex: '1 1 200px' }}>
                <input type="text" placeholder="Search by name, username or email..." value={userSearch} onChange={e => { setUserSearch(e.target.value); setUserPage(1); }} className="mgmt-input" style={{ width: '100%' }} />
              </div>
              <select value={userRoleFilter} onChange={e => { setUserRoleFilter(e.target.value as any); setUserPage(1); }} className="mgmt-select" style={{ minWidth: '115px' }}>
                <option value="all">All Roles</option>
                <option value="user">User</option>
                <option value="developer">Developer</option>
                <option value="admin">Admin</option>
              </select>
              <select value={userKeyFilter} onChange={e => { setUserKeyFilter(e.target.value as 'all' | 'has_key' | 'no_key'); setUserPage(1); }} className="mgmt-select" style={{ minWidth: '125px' }}>
                <option value="all">All API Keys</option>
                <option value="has_key">Has API Key</option>
                <option value="no_key">No API Key</option>
              </select>
              <select value={userSortBy} onChange={e => { setUserSortBy(e.target.value as any); setUserPage(1); }} className="mgmt-select" style={{ minWidth: '165px' }}>
                <option value="last_login_desc">Last Login (Newest)</option>
                <option value="last_login_asc">Last Login (Oldest)</option>
                <option value="created_at_desc">Created (Newest)</option>
                <option value="created_at_asc">Created (Oldest)</option>
                <option value="username_asc">Name (A-Z)</option>
              </select>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', minHeight: '34px', padding: '6px 10px', border: '1px solid var(--fdl-line)', borderRadius: '2px', background: 'var(--fdl-paper)', color: 'var(--fdl-ink)', fontSize: '0.84rem', cursor: 'pointer', userSelect: 'none', whiteSpace: 'nowrap' }} title="When checked, deactivated user accounts are hidden from the list">
                <input type="checkbox" checked={hideDeactivated} onChange={e => { setHideDeactivated(e.target.checked); setUserPage(1); }} style={{ width: '15px', height: '15px', cursor: 'pointer', accentColor: 'var(--fdl-blue-600)' }} />
                Hide deactivated
              </label>
            </div>

            <div className="user-table-wrapper">
              <table className="user-table">
                <thead>
                  <tr>
                    <th style={{ width: '24%', maxWidth: '220px' }}>User</th>
                    <th style={{ width: '14%', minWidth: '110px' }}>Role</th>
                    <th style={{ width: '16%', minWidth: '120px' }}>API Key</th>
                    <th style={{ width: '14%', minWidth: '100px' }}>Comments</th>
                    <th style={{ width: '20%', minWidth: '130px' }}>Last Login</th>
                    <th style={{ width: '12%', minWidth: '80px', textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {paged.length === 0 ? (
                    <tr><td colSpan={6} style={{ textAlign: 'center', padding: '24px', color: 'var(--fdl-muted)' }}>No users found matching filters.</td></tr>
                  ) : (
                    paged.map(user => {
                      const kInfo = adminApiKeys.find(k => k.user_id === user.id);
                      return (
                        <tr key={user.id} style={{ opacity: user.is_active === false ? 0.6 : 1 }}>
                          <td style={{ maxWidth: '220px' }}>
                            <div style={{ fontWeight: 700, color: 'var(--fdl-ink)', fontSize: '0.9rem', maxWidth: '220px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={user.display_name || user.username}>
                              {user.display_name || user.username}
                            </div>
                            {user.is_active === false && (
                              <span style={{ fontSize: '0.65rem', background: 'var(--fdl-red-050)', color: 'var(--fdl-red)', padding: '2px 6px', borderRadius: '2px', fontWeight: 800, marginTop: '2px', display: 'inline-block' }}>DEACTIVATED</span>
                            )}
                            <div style={{ fontSize: '0.74rem', color: 'var(--fdl-canvas0)', marginTop: '2px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              Joined {formatUserDate(user.created_at) || '—'}
                            </div>
                          </td>
                          <td>
                            <select value={user.role ?? (user.is_admin ? 'admin' : 'user')} onChange={e => handleUpdateRole(user.id, e.target.value)} className="mgmt-select" disabled={user.is_active === false} title="Developer is User plus the labeling-database switch" style={{ width: '100%', minWidth: '105px', maxWidth: '135px' }}>
                              <option value="user">User</option>
                              <option value="developer">Developer</option>
                              <option value="admin">Admin</option>
                            </select>
                          </td>
                          <td>
                            {!kInfo?.has_api_key ? (
                              <span style={{ fontSize: '0.75rem', color: 'var(--fdl-muted)' }}>None</span>
                            ) : kInfo.last_used_at ? (
                              <span style={{ fontSize: '0.73rem', fontWeight: 700, color: '#15803d', background: '#f0fdf4', border: '1px solid #bbf7d0', padding: '2px 7px', borderRadius: '2px', whiteSpace: 'nowrap' }} title={`Last used: ${new Date(kInfo.last_used_at).toLocaleString()}`}>
                                Active · {new Date(kInfo.last_used_at).toLocaleDateString()}
                              </span>
                            ) : (
                              <span style={{ fontSize: '0.73rem', fontWeight: 700, color: '#b45309', background: '#fffbeb', border: '1px solid #fde68a', padding: '2px 7px', borderRadius: '2px', whiteSpace: 'nowrap' }}>
                                Unused
                              </span>
                            )}
                          </td>
                          <td>
                            <button
                              type="button"
                              disabled={user.is_active === false}
                              onClick={() => handleToggleCommentPermission(user.id, !(user.can_comment !== false))}
                              style={{
                                padding: '2px 8px', fontSize: '0.73rem', fontWeight: 700, borderRadius: '2px',
                                color: user.can_comment !== false ? '#15803d' : '#b91c1c',
                                backgroundColor: user.can_comment !== false ? '#f0fdf4' : '#fef2f2',
                                border: `1px solid ${user.can_comment !== false ? '#bbf7d0' : '#fecaca'}`,
                                cursor: user.is_active === false ? 'not-allowed' : 'pointer',
                                whiteSpace: 'nowrap',
                              }}
                              title="Click to toggle commenting, annotations & LLM notes permission"
                            >
                              {user.can_comment !== false ? 'Enabled' : 'Disabled'}
                            </button>
                          </td>
                          <td>
                            {user.last_login ? (
                              <span style={{ fontSize: '0.84rem', color: 'var(--fdl-ink-soft)', whiteSpace: 'nowrap' }}>{formatUserDate(user.last_login)}</span>
                            ) : (
                              <span style={{ fontSize: '0.84rem', color: 'var(--fdl-muted)', fontStyle: 'italic' }}>Never</span>
                            )}
                          </td>
                          <td style={{ textAlign: 'right' }}>
                            <button onClick={() => setManagingUser(user)} className="btn-ghost" style={{ padding: '5px 12px', fontWeight: 600, fontSize: '0.78rem' }}>
                              Manage
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1rem', fontSize: '0.82rem', color: 'var(--fdl-ink-soft)' }}>
                <span>Showing {(safePage - 1) * USERS_PER_PAGE + 1}–{Math.min(safePage * USERS_PER_PAGE, filtered.length)} of {filtered.length} users</span>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button type="button" className="btn-ghost" disabled={safePage <= 1} onClick={() => setUserPage(p => Math.max(1, p - 1))} style={{ padding: '4px 10px', fontSize: '0.78rem' }}>Previous</button>
                  <span>Page {safePage} of {totalPages}</span>
                  <button type="button" className="btn-ghost" disabled={safePage >= totalPages} onClick={() => setUserPage(p => Math.min(totalPages, p + 1))} style={{ padding: '4px 10px', fontSize: '0.78rem' }}>Next</button>
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {managingUser && (
        <ManageUserModal
          key={managingUser.id}
          user={managingUser}
          isAdmin={Boolean(session?.is_admin)}
          aiModels={session?.ai_models}
          apiKeyInfo={adminApiKeys.find(k => k.user_id === managingUser.id)}
          actionInProgressUserId={actionInProgressUserId}
          onClose={() => setManagingUser(null)}
          onChangePassword={handleChangePassword}
          onToggleActive={handleToggleActive}
          onDeleteUser={handleDeleteUser}
          onSaveUserModel={handleSaveUserModel}
          onToggleCommentPermission={handleToggleCommentPermission}
          onAdminGenerateKey={handleAdminGenerateKey}
          onAdminRevokeKey={handleAdminRevokeKey}
        />
      )}
    </>
  );
}
