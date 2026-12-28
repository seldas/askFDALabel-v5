export interface User {
  id: number;
  username: string;
  display_name?: string;
  email?: string | null;
  office?: string | null;
  is_sso?: boolean;
  is_admin: boolean;
  role?: 'user' | 'developer' | 'admin';
  can_comment?: boolean;
  ai_provider: string;
  is_active?: boolean;
  api_key?: string;
  created_at?: string | null;
  last_login?: string | null;
}

export interface AdminApiKey {
  user_id: number;
  username: string;
  display_name?: string;
  role: string;
  is_active: boolean;
  has_api_key: boolean;
  api_key: string | null;
  api_key_masked: string | null;
  created_at: string | null;
  last_used_at: string | null;
}

export interface OracleFormState {
  oracle_db_env: string;
  host: string;
  port: string;
  service: string;
  user: string;
  password: string;
}

export interface OracleTestResult {
  success: boolean;
  message: string;
  elapsed_ms?: number | null;
}

export interface DbDatasetSummary {
  count: number;
  last_updated: string | null;
  last_message: string | null;
  source_file?: {
    original_filename?: string | null;
    uploaded_by?: string | null;
    updated_at?: string | null;
  } | null;
}

export interface DbUpdateLogItem {
  id: number;
  db_type: string;
  status: string;
  message: string | null;
  completed_at: string | null;
}

export interface DbOverviewState {
  datasets: Record<string, DbDatasetSummary>;
  recent_logs: DbUpdateLogItem[];
}

export function formatUserDate(isoStr?: string | null): string | null {
  if (!isoStr) return null;
  try {
    const normalized = isoStr.endsWith('Z') || isoStr.includes('+') ? isoStr : `${isoStr}Z`;
    const d = new Date(normalized);
    if (isNaN(d.getTime())) {
      const d2 = new Date(isoStr);
      if (isNaN(d2.getTime())) return isoStr;
      return d2.toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    }
    return d.toLocaleDateString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return isoStr;
  }
}
