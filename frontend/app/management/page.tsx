'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import AccessRestricted from '../components/AccessRestricted';
import Header from '../components/Header';
import { useUser } from '../context/UserContext';
import AiPreferences from './AiPreferences';
import { ApiKeyPanel } from './ApiKeyPanel';
import { DatabaseManagementPanel } from './DatabaseManagementPanel';
import { FeatureGatesPanel } from './FeatureGatesPanel';
import { McpPlaygroundPanel } from './McpPlaygroundPanel';
import { TokenUsagePanel } from './TokenUsagePanel';
import { UserOverviewPanel } from './UserOverviewPanel';
import { UsersManagementPanel } from './UsersManagementPanel';
import { formatUserDate } from './types';
import { usePersonalApiKey } from './usePersonalApiKey';
import './management.css';

export default function ManagementPage() {
  const { session, loading: sessionLoading, refreshSession, openAuthModal } = useUser();
  const router = useRouter();

  const [activeTab, setActiveTab] = useState<string>('overview');
  const [initialTabSet, setInitialTabSet] = useState(false);
  const [overviewFocusSection, setOverviewFocusSection] = useState<string | null>(null);

  const {
    apiKey,
    apiKeyCreatedAt,
    apiKeyLastUsed,
    loadingApiKey,
    generatingKey,
    revokingKey,
    handleGenerateApiKey,
    handleRevokeApiKey,
  } = usePersonalApiKey(session, activeTab, refreshSession);

  useEffect(() => {
    if (session && !initialTabSet) {
      const requestedTab = typeof window === 'undefined'
        ? null
        : new URLSearchParams(window.location.search).get('tab');
      if (session.username?.toLowerCase() === 'guest') {
        setActiveTab('tokens');
      } else if (session.is_admin) {
        if (requestedTab === 'ai' || requestedTab === 'apikey') {
          setActiveTab('overview');
        } else {
          setActiveTab(requestedTab || 'users');
        }
      } else {
        setActiveTab('overview');
        if (requestedTab) setOverviewFocusSection(requestedTab);
      }
      setInitialTabSet(true);
    }
  }, [session, initialTabSet]);

  useEffect(() => {
    if (!sessionLoading && !session?.is_authenticated) {
      router.push('/');
    }
  }, [session, sessionLoading, router]);

  useEffect(() => {
    if (session?.is_authenticated && !session.is_admin) {
      setActiveTab((prev) => (prev === 'users' ? 'tokens' : prev));
    }
  }, [session]);

  if (sessionLoading || !session?.is_authenticated) {
    return <div style={{ padding: '2rem', textAlign: 'center' }}>Verifying access...</div>;
  }

  // Admins always reach this page — Function Control lives here.
  if (!session?.is_admin && !(session?.permissions?.preferences ?? false)) {
    return (
      <AccessRestricted
        feature="Settings & Preferences"
        title="Settings & Preferences is not available for your account"
        body="An administrator controls which accounts can use saved preferences from the Function Control panel."
      />
    );
  }

  const isGuest = Boolean(session?.is_guest) || session?.username?.toLowerCase() === 'guest';

  return (
    <div className="management-container">
      <Header />

      <main className="management-main">
        <h1 className="management-title">
          {session?.is_admin ? 'System Management' : 'Settings & Preferences'}
        </h1>

        <div className={`management-workstation${session?.is_admin ? '' : ' management-workstation--single'}`}>
          {session?.is_admin && (
            <nav className="management-nav" aria-label="System management sections">
              <button
                className={`sidebar-tab ${activeTab === 'overview' ? 'active' : ''}`}
                aria-current={activeTab === 'overview' ? 'page' : undefined}
                onClick={() => setActiveTab('overview')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="3" y="3" width="7" height="7"></rect>
                  <rect x="14" y="3" width="7" height="7"></rect>
                  <rect x="14" y="14" width="7" height="7"></rect>
                  <rect x="3" y="14" width="7" height="7"></rect>
                </svg>
                Overview
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'users' ? 'active' : ''}`}
                aria-current={activeTab === 'users' ? 'page' : undefined}
                onClick={() => setActiveTab('users')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
                User Management
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'tokens' ? 'active' : ''}`}
                aria-current={activeTab === 'tokens' ? 'page' : undefined}
                onClick={() => setActiveTab('tokens')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
                {session?.is_admin ? 'Token Usage' : 'My Token Usage'}
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'mcp' ? 'active' : ''}`}
                aria-current={activeTab === 'mcp' ? 'page' : undefined}
                onClick={() => setActiveTab('mcp')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="16 18 22 12 16 6"></polyline><polyline points="8 6 2 12 8 18"></polyline></svg>
                MCP Playground
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'tools' ? 'active' : ''}`}
                aria-current={activeTab === 'tools' ? 'page' : undefined}
                onClick={() => setActiveTab('tools')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"></path></svg>
                Product Toolbox
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'functions' ? 'active' : ''}`}
                aria-current={activeTab === 'functions' ? 'page' : undefined}
                onClick={() => setActiveTab('functions')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>
                Function Control
              </button>
              <button
                className={`sidebar-tab ${activeTab === 'database' ? 'active' : ''}`}
                aria-current={activeTab === 'database' ? 'page' : undefined}
                onClick={() => setActiveTab('database')}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"></path><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"></path></svg>
                Database Maintenance
              </button>
            </nav>
          )}

          <div className="management-content">
            {activeTab === 'overview' && !isGuest && (
              <UserOverviewPanel
                session={session}
                apiKey={apiKey}
                apiKeyCreatedAt={apiKeyCreatedAt}
                apiKeyLastUsed={apiKeyLastUsed}
                loadingApiKey={loadingApiKey}
                generatingKey={generatingKey}
                revokingKey={revokingKey}
                onGenerateApiKey={handleGenerateApiKey}
                onRevokeApiKey={handleRevokeApiKey}
                onOpenChangePassword={() => openAuthModal('change_password')}
                formatUserDate={formatUserDate}
                focusSection={overviewFocusSection}
              />
            )}

            {activeTab === 'ai' && !isGuest && <AiPreferences />}

            {activeTab === 'users' && !isGuest && (
              <UsersManagementPanel session={session} onRefreshSession={refreshSession} />
            )}

            {activeTab === 'apikey' && !isGuest && (
              <ApiKeyPanel
                apiKey={apiKey}
                apiServerHost={session?.api_server_host}
                generatingKey={generatingKey}
                revokingKey={revokingKey}
                onGenerateApiKey={handleGenerateApiKey}
                onRevokeApiKey={handleRevokeApiKey}
              />
            )}

            {activeTab === 'tokens' && (
              <TokenUsagePanel isAdmin={Boolean(session?.is_admin)} />
            )}

            {activeTab === 'mcp' && !isGuest && (
              <McpPlaygroundPanel
                apiKey={apiKey}
                generatingKey={generatingKey}
                onGenerateApiKey={handleGenerateApiKey}
              />
            )}

            {activeTab === 'tools' && session?.is_admin && (
              <FeatureGatesPanel mode="tools" onSessionRefresh={refreshSession} />
            )}

            {activeTab === 'functions' && session?.is_admin && (
              <FeatureGatesPanel mode="functions" onSessionRefresh={refreshSession} />
            )}

            {activeTab === 'database' && session?.is_admin && (
              <DatabaseManagementPanel />
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
