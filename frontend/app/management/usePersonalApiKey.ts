'use client';

import { useEffect, useState } from 'react';

interface PersonalApiKeySession {
  username?: string;
  api_key?: string | null;
  api_key_created_at?: string | null;
  api_key_last_used?: string | null;
}

export function usePersonalApiKey(
  session: PersonalApiKeySession | null | undefined,
  activeTab: string,
  refreshSession?: () => Promise<void> | void,
) {
  const [apiKey, setApiKey] = useState<string | null>(null);
  const [apiKeyCreatedAt, setApiKeyCreatedAt] = useState<string | null>(null);
  const [apiKeyLastUsed, setApiKeyLastUsed] = useState<string | null>(null);
  const [loadingApiKey, setLoadingApiKey] = useState(false);
  const [generatingKey, setGeneratingKey] = useState(false);
  const [revokingKey, setRevokingKey] = useState(false);

  const fetchApiKey = async () => {
    setLoadingApiKey(true);
    try {
      const res = await fetch('/api/dashboard/auth/api-key');
      const data = await res.json();
      if (data.success) {
        setApiKey(data.api_key || null);
        setApiKeyCreatedAt(data.api_key_created_at || null);
        setApiKeyLastUsed(data.api_key_last_used || null);
      }
    } catch (e) {
      console.error('Failed to fetch API key', e);
    }
    setLoadingApiKey(false);
  };

  useEffect(() => {
    if (session && session.username?.toLowerCase() !== 'guest') {
      if (session.api_key !== undefined) {
        setApiKey(session.api_key);
        setApiKeyCreatedAt(session.api_key_created_at || null);
        setApiKeyLastUsed(session.api_key_last_used || null);
      } else if (activeTab === 'apikey' || activeTab === 'overview' || activeTab === 'mcp') {
        fetchApiKey();
      }
    }
  }, [session, activeTab]);

  const handleGenerateApiKey = async (): Promise<boolean> => {
    if (
      apiKey &&
      !window.confirm(
        'Generating a new API key will replace and invalidate your current key immediately. Are you sure you want to continue?',
      )
    ) {
      return false;
    }
    setGeneratingKey(true);
    let ok = false;
    try {
      const res = await fetch('/api/dashboard/auth/api-key/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      const data = await res.json();
      if (data.success) {
        setApiKey(data.api_key);
        setApiKeyCreatedAt(data.api_key_created_at || null);
        setApiKeyLastUsed(data.api_key_last_used || null);
        ok = true;
        if (typeof refreshSession === 'function') {
          refreshSession();
        }
      } else {
        alert(data.error || 'Failed to generate API key');
      }
    } catch (e) {
      console.error(e);
      alert('Error generating API key');
    }
    setGeneratingKey(false);
    return ok;
  };

  const handleRevokeApiKey = async (): Promise<boolean> => {
    if (
      !window.confirm(
        'Are you sure you want to revoke your API key? Any applications or scripts using this key will no longer be authenticated.',
      )
    ) {
      return false;
    }
    setRevokingKey(true);
    let ok = false;
    try {
      const res = await fetch('/api/dashboard/auth/api-key', {
        method: 'DELETE',
      });
      const data = await res.json();
      if (data.success) {
        setApiKey(null);
        setApiKeyCreatedAt(null);
        setApiKeyLastUsed(null);
        ok = true;
        if (typeof refreshSession === 'function') {
          refreshSession();
        }
      } else {
        alert(data.error || 'Failed to revoke API key');
      }
    } catch (e) {
      console.error(e);
      alert('Error revoking API key');
    }
    setRevokingKey(false);
    return ok;
  };

  return {
    apiKey,
    apiKeyCreatedAt,
    apiKeyLastUsed,
    loadingApiKey,
    generatingKey,
    revokingKey,
    handleGenerateApiKey,
    handleRevokeApiKey,
  };
}
