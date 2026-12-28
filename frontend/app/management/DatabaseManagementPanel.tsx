'use client';

import { Fragment, useCallback, useEffect, useState } from 'react';
import {
  CompletedUpdateModal,
  ConfirmDbUpdateModal,
  TaskLogModal,
  TaskProgressBar,
} from './DatabaseModals';
import {
  OracleSettingsDrawer,
  OracleStatusToolbar,
  useOracleSettings,
} from './OracleSettingsCard';
import type { DbOverviewState } from './types';

const DB_GROUPS = [
  {
    groupKey: 'labeling',
    title: 'Labeling & Reference Databases',
    hasOracleBar: true,
    items: [
      { id: 'monthly_labeling', name: 'Monthly Label Update', sub: 'DailyMed SPL incremental import', fileType: 'dailymed', accept: '.zip', canonicalName: 'dailymed_monthly_update.zip' },
      { id: 'orangebook', name: 'Orange Book', sub: 'RLD / RS & therapeutic equivalence', fileType: 'orangebook', accept: '.zip', canonicalName: 'EOBZIP.zip' },
      { id: 'epc', name: 'Pharmacologic Class Indexing', sub: 'EPC, MoA, and physiologic effect', fileType: 'pharmacologic_class', accept: '.zip', canonicalName: 'pharmacologic_class_indexing_spl_files.zip' },
    ],
  },
  {
    groupKey: 'safety',
    title: 'Safety & Terminology',
    hasOracleBar: false,
    items: [
      { id: 'drugtox', name: 'AskDrugTox (Excel)', sub: 'Import harmonized toxicity workbook', fileType: 'askdrugtox', accept: '.xlsx', canonicalName: 'askdrugtox_update.xlsx' },
      { id: 'generate_drugtox', name: 'Generate DrugTox (LLM)', sub: 'Dynamic DILI / DICT / DIRI generation', fileType: null, accept: '', canonicalName: '' },
      { id: 'meddra', name: 'MedDRA Dictionary', sub: 'SOC, HLGT, HLT, and PT hierarchy', fileType: 'meddra', accept: '.zip', canonicalName: 'meddra.zip' },
    ],
  },
];

export function DatabaseManagementPanel() {
  const oracle = useOracleSettings(true);

  const [workers, setWorkers] = useState(4);
  const [useLocalDB, setUseLocalDB] = useState(false);
  const [dataFiles, setDataFiles] = useState<any[]>([]);
  const [uploadingFileType, setUploadingFileType] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState<Record<string, number>>({});
  const [dbOverview, setDbOverview] = useState<DbOverviewState>({ datasets: {}, recent_logs: [] });
  const [showDbHistory, setShowDbHistory] = useState(false);

  // Active task & modal states
  const [activeTasks, setActiveTasks] = useState<Record<number, any>>({});
  const [dbStatus, setDbStatus] = useState<Record<string, any>>({});
  const [pendingUpdateType, setPendingUpdateType] = useState<string | null>(null);
  const [pendingUpdateStats, setPendingUpdateStats] = useState<any>(null);
  const [loadingStats, setLoadingStats] = useState(false);
  const [completedUpdateTask, setCompletedUpdateTask] = useState<any>(null);
  const [selectedLogs, setSelectedLogs] = useState<string | null>(null);
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [isLogModalOpen, setIsLogModalOpen] = useState(false);

  const refreshDataFiles = useCallback(async () => {
    try {
      const [filesRes, overviewRes] = await Promise.all([
        fetch('/api/dashboard/admin/data_files'),
        fetch('/api/dashboard/admin/db_overview'),
      ]);
      const filesData = await filesRes.json();
      if (filesData.success) setDataFiles(filesData.files || []);
      const overviewData = await overviewRes.json();
      if (overviewData.success) {
        setDbOverview({
          datasets: overviewData.datasets || {},
          recent_logs: overviewData.recent_logs || [],
        });
      }
    } catch (err) {
      console.error('Unable to read managed data files', err);
    }
  }, []);

  useEffect(() => {
    refreshDataFiles();
  }, [refreshDataFiles]);

  // Poll active background tasks
  useEffect(() => {
    const taskIds = Object.keys(activeTasks).map(Number);
    if (taskIds.length === 0) return;

    const interval = setInterval(async () => {
      for (const id of taskIds) {
        try {
          const res = await fetch(`/api/dashboard/admin/tasks/${id}`);
          const data = await res.json();
          if (data.success) {
            const task = data.task;
            if (task.status === 'completed' && activeTasks[id]?.status !== 'completed') {
              setCompletedUpdateTask(task);
            }
            setActiveTasks(prev => ({ ...prev, [id]: task }));
            setDbStatus(prev => ({ ...prev, [task.type]: task }));
            if (task.status === 'completed' || task.status === 'failed') {
              setActiveTasks(prev => {
                const next = { ...prev };
                delete next[id];
                return next;
              });
            }
          }
        } catch (err) {
          console.error(`Poll error for task ${id}`, err);
        }
      }
    }, 2000);

    return () => clearInterval(interval);
  }, [activeTasks]);

  // Poll logs while log modal is open for an active task
  useEffect(() => {
    if (!isLogModalOpen || !selectedTaskId) return;
    const task = activeTasks[selectedTaskId];
    if (!task || (task.status !== 'processing' && task.status !== 'pending')) return;

    const interval = setInterval(async () => {
      try {
        const res = await fetch(`/api/dashboard/admin/tasks/${selectedTaskId}/logs`);
        const data = await res.json();
        if (data.success) setSelectedLogs(data.logs);
      } catch (err) {
        console.error('Error polling logs', err);
      }
    }, 2000);

    return () => clearInterval(interval);
  }, [isLogModalOpen, selectedTaskId, activeTasks]);

  const openLogsModal = async (taskId: number) => {
    try {
      const res = await fetch(`/api/dashboard/admin/tasks/${taskId}/logs`);
      const data = await res.json();
      if (data.success) {
        setSelectedLogs(data.logs);
        setSelectedTaskId(taskId);
        setIsLogModalOpen(true);
      } else {
        alert(data.error || 'Failed to fetch logs');
      }
    } catch {
      alert('Error fetching logs');
    }
  };

  const uploadDataFile = async (fileType: string, file: File) => {
    setUploadingFileType(fileType);
    setUploadProgress(prev => ({ ...prev, [fileType]: 0 }));
    try {
      const init = await fetch('/api/dashboard/admin/data_files/upload/init', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: fileType, name: file.name, size: file.size }),
      });
      const initData = await init.json();
      if (!initData.success) throw new Error(initData.error || 'Could not start upload');
      const chunkSize = 10 * 1024 * 1024;
      let offset = initData.received || 0;
      while (offset < file.size) {
        const chunk = file.slice(offset, Math.min(offset + chunkSize, file.size));
        const part = await fetch(`/api/dashboard/admin/data_files/upload/${initData.upload_id}/chunk`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/octet-stream', 'X-Upload-Offset': String(offset) },
          body: chunk,
        });
        const partData = await part.json();
        if (!partData.success) throw new Error(partData.error || 'Upload interrupted');
        offset = partData.received;
        setUploadProgress(prev => ({ ...prev, [fileType]: Math.round((offset / file.size) * 100) }));
      }
      const complete = await fetch(`/api/dashboard/admin/data_files/upload/${initData.upload_id}/complete`, { method: 'POST' });
      const completeData = await complete.json();
      if (!completeData.success) throw new Error(completeData.error || 'Could not finish upload');
      await refreshDataFiles();
    } catch (err: any) {
      alert(err.message || 'Upload failed. You can choose the file again to resume with a new upload session.');
    } finally {
      setUploadingFileType(null);
    }
  };

  const handleUpdateClick = async (type: string) => {
    setLoadingStats(true);
    setPendingUpdateType(type);
    try {
      const preflight = await fetch(`/api/dashboard/admin/update_preflight/${type}`);
      const preflightData = await preflight.json();
      if (preflightData.warning) {
        if (!preflightData.file?.exists) {
          alert(`${preflightData.warning}\n\nUpload the required file in Managed data files before starting this update.`);
          setPendingUpdateType(null);
          return;
        }
        if (!window.confirm(`${preflightData.warning}\n\nContinue with this local file?`)) {
          setPendingUpdateType(null);
          return;
        }
      }
      const res = await fetch(`/api/dashboard/admin/db_stats/${type}`);
      const data = await res.json();
      if (data.success) {
        setPendingUpdateStats(data.stats);
      } else {
        alert('Failed to load stats: ' + data.error);
        setPendingUpdateType(null);
      }
    } catch (err) {
      console.error('Fetch stats error', err);
      setPendingUpdateType(null);
    } finally {
      setLoadingStats(false);
    }
  };

  const triggerUpdate = async (type: string) => {
    setPendingUpdateType(null);
    setPendingUpdateStats(null);
    try {
      const bodyPayload: any = { type, confirm_file_warning: true };
      if (type === 'monthly_labeling') bodyPayload.workers = workers;
      else if (type === 'generate_drugtox') bodyPayload.local = useLocalDB;
      const res = await fetch('/api/dashboard/admin/update_db', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(bodyPayload),
      });
      const data = await res.json();
      if (data.success) {
        const taskId = data.task_id;
        setActiveTasks(prev => ({ ...prev, [taskId]: { id: taskId, type, status: 'processing', progress: 0 } }));
        setDbStatus(prev => ({ ...prev, [type]: { id: taskId, type, status: 'processing', progress: 0 } }));
      } else {
        alert(data.error || 'Failed to trigger update');
      }
    } catch (err) {
      console.error('Trigger update error', err);
    }
  };

  return (
    <>
      <section className="mgmt-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap', marginBottom: '1.5rem' }}>
          <div>
            <h2 className="section-title" style={{ margin: 0 }}>Database Maintenance</h2>
            <p style={{ color: 'var(--fdl-canvas0)', fontSize: '0.85rem', margin: '4px 0 0' }}>
              Manage source packages and synchronize local PostgreSQL datasets. Previous files are archived automatically.
            </p>
          </div>
          <button type="button" onClick={refreshDataFiles} className="btn-ghost" style={{ padding: '6px 12px', fontSize: '0.8rem' }}>
            Refresh
          </button>
        </div>

        {DB_GROUPS.map(group => (
          <div key={group.groupKey} style={{ marginBottom: '1.75rem', border: '1px solid var(--fdl-line)', borderRadius: '4px', background: 'white', overflow: 'hidden' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap', padding: '12px 16px', background: 'var(--fdl-canvas)', borderBottom: '1px solid var(--fdl-line)' }}>
              <span style={{ fontSize: '0.88rem', fontWeight: 800, color: 'var(--fdl-ink)', letterSpacing: '0.01em' }}>
                {group.title}
              </span>
              {group.hasOracleBar && <OracleStatusToolbar oracle={oracle} />}
            </div>

            {group.hasOracleBar && oracle.showOracleSettings && <OracleSettingsDrawer oracle={oracle} />}

            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', tableLayout: 'fixed', minWidth: '720px' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--fdl-line)', background: '#fcfcfd' }}>
                    <th style={{ width: '28%', padding: '9px 16px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--fdl-canvas0)' }}>Dataset</th>
                    <th style={{ width: '22%', padding: '9px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--fdl-canvas0)' }}>Last Synced &amp; Size</th>
                    <th style={{ width: '30%', padding: '9px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--fdl-canvas0)' }}>Source Package / Options</th>
                    <th style={{ width: '20%', padding: '9px 16px', textAlign: 'right', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--fdl-canvas0)' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {group.items.map((item, idx) => {
                    const fileStat = item.fileType ? dataFiles.find(f => f.type === item.fileType) : null;
                    const busyUpload = item.fileType ? uploadingFileType === item.fileType : false;
                    const info = dbOverview.datasets[item.id];
                    const task = dbStatus[item.id];
                    const lastStr = info?.last_updated
                      ? new Date(info.last_updated).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
                      : 'Never synced';
                    const dotColor = fileStat?.exists ? (fileStat.stale ? '#d97706' : '#16a34a') : '#dc2626';

                    return (
                      <Fragment key={item.id}>
                        <tr style={{ borderTop: idx === 0 ? 'none' : '1px solid var(--fdl-line)' }}>
                          <td style={{ padding: '12px 16px', verticalAlign: 'middle' }}>
                            <div style={{ fontWeight: 700, fontSize: '0.88rem', color: 'var(--fdl-ink)' }}>{item.name}</div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--fdl-canvas0)', marginTop: '2px' }}>{item.sub}</div>
                          </td>

                          <td style={{ padding: '12px', verticalAlign: 'middle' }}>
                            <div style={{ fontSize: '0.8rem', fontWeight: 600, color: info?.last_updated ? 'var(--fdl-ink-soft)' : 'var(--fdl-muted)' }}>{lastStr}</div>
                            <div style={{ fontSize: '0.74rem', color: 'var(--fdl-canvas0)', marginTop: '2px' }}>
                              {info ? `${info.count.toLocaleString()} records` : '—'}
                            </div>
                          </td>

                          <td style={{ padding: '12px', verticalAlign: 'middle' }}>
                            {item.fileType ? (
                              <div style={{ fontSize: '0.76rem' }}>
                                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--fdl-ink)' }}>
                                  <span style={{ width: '7px', height: '7px', borderRadius: '50%', background: dotColor, flexShrink: 0 }} />
                                  <span style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={fileStat?.original_filename || item.canonicalName}>
                                    {busyUpload
                                      ? `Uploading ${uploadProgress[item.fileType] || 0}%…`
                                      : fileStat?.exists
                                        ? (fileStat.original_filename || item.canonicalName)
                                        : 'No file uploaded'}
                                  </span>
                                </div>
                                {fileStat?.exists && !busyUpload && (
                                  <div style={{ fontSize: '0.71rem', color: 'var(--fdl-canvas0)', marginTop: '3px', paddingLeft: '13px' }}>
                                    {(fileStat.size / 1024 / 1024).toFixed(1)} MB · {new Date(fileStat.updated_at).toLocaleDateString()}
                                    {fileStat.uploaded_by ? ` · ${fileStat.uploaded_by}` : ''}
                                  </div>
                                )}
                                {item.id === 'monthly_labeling' && (
                                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', fontSize: '0.72rem', color: 'var(--fdl-ink-soft)', marginTop: '5px', paddingLeft: '13px' }}>
                                    <span>Workers:</span>
                                    <select value={workers} onChange={(e) => setWorkers(Number(e.target.value))} style={{ padding: '2px 6px', borderRadius: '2px', border: '1px solid var(--fdl-line)', fontSize: '0.72rem', background: 'white' }}>
                                      <option value={1}>1</option>
                                      <option value={4}>4</option>
                                      <option value={10}>10</option>
                                    </select>
                                  </label>
                                )}
                              </div>
                            ) : (
                              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '0.78rem', color: 'var(--fdl-ink-soft)', cursor: 'pointer', userSelect: 'none' }}>
                                <input type="checkbox" checked={useLocalDB} onChange={(e) => setUseLocalDB(e.target.checked)} style={{ width: '14px', height: '14px', cursor: 'pointer', accentColor: 'var(--fdl-blue-600)' }} />
                                Use Local DB (Postgres)
                              </label>
                            )}
                          </td>

                          <td style={{ padding: '12px 16px', verticalAlign: 'middle', textAlign: 'right' }}>
                            <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                              {item.fileType && (
                                <label className="btn-ghost" style={{ padding: '5px 10px', fontSize: '0.75rem', cursor: busyUpload ? 'wait' : 'pointer', opacity: busyUpload ? 0.6 : 1 }}>
                                  {busyUpload ? 'Uploading…' : 'Upload'}
                                  <input type="file" accept={item.accept} disabled={busyUpload} style={{ display: 'none' }} onChange={e => { const file = e.target.files?.[0]; if (file && item.fileType) uploadDataFile(item.fileType, file); e.currentTarget.value = ''; }} />
                                </label>
                              )}
                              <button onClick={() => handleUpdateClick(item.id)} className="btn-update" style={{ padding: '5px 12px', fontSize: '0.75rem' }} disabled={task?.status === 'processing'}>
                                {task?.status === 'processing' ? 'Running…' : 'Update'}
                              </button>
                            </div>
                          </td>
                        </tr>
                        {task && (
                          <tr>
                            <td colSpan={4} style={{ padding: '0 16px 12px', background: 'white' }}>
                              <TaskProgressBar progress={task.progress} status={task.status} message={task.message} taskId={task.id} onOpenLogs={openLogsModal} />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))}

        {/* Recent Update History */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '0.5rem' }}>
          <button type="button" className="btn-ghost" style={{ fontSize: '0.8rem' }} onClick={() => setShowDbHistory(v => !v)}>
            {showDbHistory ? 'Hide Update History' : `Recent Update History (${dbOverview.recent_logs.length})`}
          </button>
          <span style={{ fontSize: '0.74rem', color: 'var(--fdl-canvas0)' }}>
            Background updates replace existing records using <code>--force</code>.
          </span>
        </div>

        {showDbHistory && (
          <div style={{ marginTop: '0.75rem', border: '1px solid var(--fdl-line)', borderRadius: '4px', overflow: 'hidden' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ background: 'var(--fdl-canvas)', borderBottom: '1px solid var(--fdl-line)' }}>
                  <th style={{ padding: '8px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--fdl-canvas0)' }}>Database</th>
                  <th style={{ padding: '8px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--fdl-canvas0)' }}>Completed At</th>
                  <th style={{ padding: '8px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--fdl-canvas0)' }}>Status</th>
                  <th style={{ padding: '8px 12px', textAlign: 'left', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--fdl-canvas0)' }}>Details</th>
                </tr>
              </thead>
              <tbody>
                {dbOverview.recent_logs.length === 0 ? (
                  <tr><td colSpan={4} style={{ textAlign: 'center', padding: '16px', fontSize: '0.82rem', color: 'var(--fdl-muted)' }}>No update logs recorded yet.</td></tr>
                ) : (
                  dbOverview.recent_logs.map((log, i) => (
                    <tr key={log.id} style={{ borderTop: i === 0 ? 'none' : '1px solid var(--fdl-line)' }}>
                      <td style={{ padding: '8px 12px', fontWeight: 700, fontSize: '0.8rem', color: 'var(--fdl-ink-soft)' }}>{log.db_type}</td>
                      <td style={{ padding: '8px 12px', fontSize: '0.8rem', color: 'var(--fdl-canvas0)' }}>
                        {log.completed_at ? new Date(log.completed_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' }) : '—'}
                      </td>
                      <td style={{ padding: '8px 12px', fontSize: '0.78rem', fontWeight: 600, color: log.status === 'completed' ? '#15803d' : '#b91c1c' }}>{log.status}</td>
                      <td style={{ padding: '8px 12px', fontSize: '0.78rem', color: 'var(--fdl-ink-soft)' }}>{log.message || '—'}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {isLogModalOpen && (
        <TaskLogModal
          taskId={selectedTaskId}
          logs={selectedLogs}
          onClose={() => { setIsLogModalOpen(false); setSelectedTaskId(null); }}
        />
      )}

      {pendingUpdateType && (
        <ConfirmDbUpdateModal
          updateType={pendingUpdateType}
          loadingStats={loadingStats}
          stats={pendingUpdateStats}
          onCancel={() => setPendingUpdateType(null)}
          onConfirm={() => triggerUpdate(pendingUpdateType)}
        />
      )}

      {completedUpdateTask && (
        <CompletedUpdateModal
          task={completedUpdateTask}
          onClose={() => setCompletedUpdateTask(null)}
        />
      )}
    </>
  );
}
