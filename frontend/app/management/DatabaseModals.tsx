'use client';

import { useEffect, useRef, useState } from 'react';

interface TaskProgressBarProps {
  progress: number;
  status: string;
  message?: string;
  taskId?: number;
  onOpenLogs: (taskId: number) => void;
}

export function TaskProgressBar({ progress, status, message, taskId, onOpenLogs }: TaskProgressBarProps) {
  const isError = status === 'failed';
  const isComplete = status === 'completed';

  const cancelTask = async () => {
    if (!taskId) return;
    if (!window.confirm('Are you sure you want to cancel this task?')) return;
    try {
      const res = await fetch(`/api/dashboard/admin/tasks/${taskId}/cancel`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) alert(data.error || 'Failed to cancel task');
    } catch {
      alert('Error cancelling task');
    }
  };

  return (
    <div style={{ marginTop: '10px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.7rem', marginBottom: '4px' }}>
        <span style={{ fontWeight: 700, color: isError ? 'var(--fdl-red)' : (isComplete ? 'var(--fdl-green)' : 'var(--fdl-blue-600)'), display: 'flex', alignItems: 'center', gap: '8px' }}>
          {status.toUpperCase()}: {message || ''}
          {taskId && (
            <button
              onClick={(e) => { e.stopPropagation(); onOpenLogs(taskId); }}
              style={{
                background: 'var(--fdl-line-soft)',
                border: '1px solid var(--fdl-line)',
                borderRadius: '2px',
                padding: '1px 6px',
                fontSize: '0.6rem',
                cursor: 'pointer',
                fontWeight: 800,
              }}
            >
              VIEW LOGS
            </button>
          )}
          {taskId && (status === 'processing' || status === 'pending') && (
            <button
              onClick={(e) => { e.stopPropagation(); cancelTask(); }}
              style={{
                background: 'var(--fdl-red-050)',
                color: 'var(--fdl-red)',
                border: '1px solid var(--fdl-red-050)',
                borderRadius: '2px',
                padding: '1px 6px',
                fontSize: '0.6rem',
                cursor: 'pointer',
                fontWeight: 800,
              }}
            >
              CANCEL
            </button>
          )}
        </span>
        <span style={{ fontWeight: 800 }}>{progress}%</span>
      </div>
      <div style={{ width: '100%', height: '6px', background: 'var(--fdl-line)', borderRadius: '2px', overflow: 'hidden' }}>
        <div
          style={{
            width: `${progress}%`,
            height: '100%',
            background: isError ? 'var(--fdl-red)' : (isComplete ? 'var(--fdl-green)' : 'var(--fdl-blue-600)'),
            transition: 'width 0.4s ease',
          }}
        />
      </div>
    </div>
  );
}

interface TaskLogModalProps {
  taskId: number | null;
  logs: string | null;
  onClose: () => void;
}

export function TaskLogModal({ taskId, logs, onClose }: TaskLogModalProps) {
  const [shouldAutoScroll, setShouldAutoScroll] = useState(true);
  const logScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (logScrollRef.current && shouldAutoScroll) {
      logScrollRef.current.scrollTop = logScrollRef.current.scrollHeight;
    }
  }, [logs, shouldAutoScroll]);

  const handleScroll = () => {
    const container = logScrollRef.current;
    if (!container) return;
    setShouldAutoScroll(container.scrollHeight - container.clientHeight - container.scrollTop <= 50);
  };

  return (
    <div
      style={{
        position: 'fixed',
        top: 0, left: 0, right: 0, bottom: 0,
        background: 'rgba(7, 31, 61, 0.58)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 10000,
        padding: '40px',
      }}
      onClick={onClose}
    >
      <div
        style={{
          width: '100%',
          maxWidth: '900px',
          maxHeight: '80vh',
          background: 'var(--fdl-ink)',
          borderRadius: '2px',
          display: 'flex',
          flexDirection: 'column',
          boxShadow: 'var(--fdl-elevation-3, 0 12px 32px rgba(7, 31, 61, 0.18))',
          borderTop: '3px solid var(--fdl-blue-600)',
        }}
        onClick={e => e.stopPropagation()}
      >
        <div style={{ padding: '1.25rem', borderBottom: '1px solid var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ margin: 0, color: 'var(--fdl-canvas)', fontWeight: 800 }}>
            Task Execution Logs {taskId ? `(ID: ${taskId})` : ''}
          </h3>
          <button
            onClick={onClose}
            style={{ background: 'var(--fdl-ink-soft)', border: 'none', borderRadius: '2px', color: 'var(--fdl-muted)', padding: '4px 12px', cursor: 'pointer', fontWeight: 700 }}
          >
            CLOSE
          </button>
        </div>
        <div
          ref={logScrollRef}
          onScroll={handleScroll}
          style={{
            flex: 1,
            padding: '1.5rem',
            overflowY: 'auto',
            fontFamily: 'monospace',
            fontSize: '0.85rem',
            lineHeight: 1.6,
            color: 'var(--fdl-line)',
            whiteSpace: 'pre-wrap',
            background: 'var(--fdl-ink)',
          }}
        >
          {logs || 'No logs available for this task.'}
        </div>
      </div>
    </div>
  );
}

interface ConfirmDbUpdateModalProps {
  updateType: string;
  loadingStats: boolean;
  stats: any;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmDbUpdateModal({
  updateType,
  loadingStats,
  stats,
  onCancel,
  onConfirm,
}: ConfirmDbUpdateModalProps) {
  return (
    <div className="modal-overlay" onClick={() => !loadingStats && onCancel()}>
      <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '500px', width: '90%', padding: '2rem', borderRadius: '2px', background: 'white' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
          <h3 style={{ margin: 0, fontSize: '1.2rem', color: 'var(--fdl-ink)' }}>Confirm Database Update</h3>
        </div>

        {loadingStats ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--fdl-canvas0)' }}>
            Fetching current database statistics...
          </div>
        ) : stats ? (
          <div>
            <p style={{ color: 'var(--fdl-ink-soft)', marginBottom: '1.5rem' }}>
              You are about to run the update script for <strong>{updateType}</strong>.
              Existing data will be overwritten or updated.
            </p>
            <div style={{ background: 'var(--fdl-canvas)', padding: '1rem', borderRadius: '2px', border: '1px solid var(--fdl-line)', marginBottom: '1.5rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0', color: 'var(--fdl-ink)', fontSize: '0.9rem' }}>Current Database Stats</h4>
              {stats.total_count ? (
                <>
                  <div style={{ fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between' }}>
                    <span>Total MedDRA Records:</span>
                    <span style={{ fontWeight: 600 }}>{stats.total_count.toLocaleString()}</span>
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between' }}>
                    <span>SOC Terms:</span>
                    <span style={{ fontWeight: 600 }}>{stats.soc_count.toLocaleString()}</span>
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between', marginTop: '0.25rem' }}>
                    <span>Last Updated Date:</span>
                    <span style={{ fontWeight: 600 }}>{stats.last_date || 'N/A'}</span>
                  </div>
                </>
              ) : (
                <>
                  <div style={{ fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between' }}>
                    <span>Total Records:</span>
                    <span style={{ fontWeight: 600 }}>{stats.count?.toLocaleString() || 0}</span>
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--fdl-ink-soft)', display: 'flex', justifyContent: 'space-between', marginTop: '0.25rem' }}>
                    <span>Last Updated Date:</span>
                    <span style={{ fontWeight: 600 }}>{stats.last_date || 'N/A'}</span>
                  </div>
                </>
              )}
            </div>
            <div style={{ display: 'flex', gap: '1rem', justifyContent: 'flex-end' }}>
              <button onClick={onCancel} className="btn-ghost">Cancel</button>
              <button onClick={onConfirm} className="btn-primary">Confirm Update</button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

interface CompletedUpdateModalProps {
  task: any;
  onClose: () => void;
}

export function CompletedUpdateModal({ task, onClose }: CompletedUpdateModalProps) {
  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '500px', width: '90%', padding: '2rem', borderRadius: '2px', background: 'white' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
          <div style={{ color: 'var(--fdl-green)' }}>
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path>
              <polyline points="22 4 12 14.01 9 11.01"></polyline>
            </svg>
          </div>
          <h3 style={{ margin: 0, fontSize: '1.2rem', color: 'var(--fdl-ink)' }}>Update Completed</h3>
        </div>

        <p style={{ color: 'var(--fdl-ink-soft)', marginBottom: '1.5rem', lineHeight: 1.5 }}>
          The database update task for <strong>{task.type}</strong> has finished successfully.
        </p>

        {task.message && (
          <div style={{ background: 'var(--fdl-green-050)', padding: '1rem', borderRadius: '2px', border: '1px solid var(--fdl-green)', marginBottom: '1.5rem' }}>
            <h4 style={{ margin: '0 0 0.5rem 0', color: 'var(--fdl-green)', fontSize: '0.9rem' }}>Summary</h4>
            <div style={{ fontSize: '0.85rem', color: 'var(--fdl-green)' }}>{task.message}</div>
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button onClick={onClose} className="btn-primary">Close</button>
        </div>
      </div>
    </div>
  );
}
