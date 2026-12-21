import React, { useState } from 'react';
import { CalendarClock, Download, Play, ShieldCheck, Upload } from 'lucide-react';
import { api } from '../api';
import type { SystemStatus } from '../types';
import { ConfirmDialog } from './ConfirmDialog';

interface Props {
  profile: import('../types').ProfileData | null;
  onRefresh: () => Promise<void>;
  status: SystemStatus | null;
  auditEvents: Array<Record<string, unknown>>;
}

interface DailyRun {
  day: string;
  status: string;
  windows: number;
  sources_read: number;
  sources_successful: number;
  new_listings: number | null;
  briefing: string | null;
}

export const SystemSettings: React.FC<Props> = ({ status, auditEvents, profile, onRefresh }) => {
  const hosted = status?.environment === 'production';
  const [opsMsg, setOpsMsg] = useState('');
  const [opsErr, setOpsErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [restoreConfirm, setRestoreConfirm] = useState<{
    mode: 'profile' | 'full';
    file: File;
    title: string;
    description: string;
    confirmLabel: string;
  } | null>(null);

  const [scheduler, setScheduler] = useState<Record<string, unknown>>({});
  const scheduleActive = Boolean(scheduler.scheduler_running && !scheduler.scheduler_paused);
  React.useEffect(() => {
    api
      .getSchedulerStatus()
      .then(setScheduler)
      .catch((e) => setOpsErr(String(e)));
  }, [profile]);
  const [insights, setInsights] = useState<Record<string, unknown>>({});
  const [features, setFeatures] = useState<Record<string, boolean>>({});
  const [learning, setLearning] = useState<Record<string, unknown> | null>(null);
  React.useEffect(() => {
    api
      .getWeeklyInsights()
      .then(setInsights)
      .catch((e) => setOpsErr(String(e)));
    api
      .getFeatures()
      .then(setFeatures)
      .catch(() => {});
  }, [profile]);
  const clockTime = (cron: string | undefined) => {
    const parts = (cron || '0 6').split(' ');
    return parts[1].padStart(2, '0') + ':' + parts[0].padStart(2, '0');
  };
  const toggle = async (
    enabled: boolean,
    notifications: boolean,
    schedule: Record<string, string> = {},
  ) => {
    setBusy(true);
    setOpsErr('');
    setOpsMsg('');
    try {
      setScheduler(await api.configureScheduler(enabled, notifications, schedule));
      await onRefresh();
      setOpsMsg('Automation settings saved.');
    } catch (e) {
      setOpsErr(String(e));
    } finally {
      setBusy(false);
    }
  };
  if (!status) {
    return <div className="card">Loading system settings...</div>;
  }

  const handleBackupDownload = async () => {
    setBusy(true);
    setOpsErr('');
    try {
      const res = await api.createBackup();
      await api.downloadFullBackup(String(res.filename));
      setOpsMsg(`Created backup archive (${String(res.filename)} · ${String(res.bytes)} bytes).`);
    } catch (err) {
      setOpsErr(err instanceof Error ? err.message : 'Backup failed');
    } finally {
      setBusy(false);
    }
  };

  const executeRestore = async (req: { mode: 'profile' | 'full'; file: File }) => {
    setBusy(true);
    setOpsErr('');
    try {
      if (req.mode === 'profile') {
        const res = req.file.name.toLowerCase().endsWith('.zip')
          ? await api.restoreEncrypted(req.file)
          : await api.restoreBackup(JSON.parse(await req.file.text()));
        await onRefresh();
        setOpsMsg(
          `Restored profile #${String(res.profile_id)} (${String(res.evidence_count)} evidence entries).`,
        );
      } else {
        const res = await api.restoreFullArchive(req.file);
        await onRefresh();
        setOpsMsg(
          `Restored full encrypted bundle (apps: ${String(res.applications_restored)}, files: ${String(res.files_restored)} · dry-run forced ON).`,
        );
      }
    } catch (err) {
      setOpsErr(
        err instanceof Error
          ? err.message
          : req.mode === 'profile'
            ? 'Invalid backup file'
            : 'Invalid encrypted full backup archive',
      );
    } finally {
      setBusy(false);
    }
  };

  const handleRestoreFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setRestoreConfirm({
      mode: 'profile',
      file,
      title: 'Restore Profile Snapshot',
      description: `Replace profile facts and answers with "${file.name}"? You will need to confirm the restored facts.`,
      confirmLabel: 'Restore Profile',
    });
  };

  const handleFullBackupDownload = async () => {
    setBusy(true);
    setOpsErr('');
    try {
      const res = await api.createFullBackup();
      await api.downloadFullBackup(res.filename);
      setOpsMsg(`Created & downloaded full encrypted backup (${res.filename} · ${res.bytes} bytes).`);
    } catch (err) {
      setOpsErr(err instanceof Error ? err.message : 'Full backup failed');
    } finally {
      setBusy(false);
    }
  };

  const handleFullRestoreFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setRestoreConfirm({
      mode: 'full',
      file,
      title: 'Restore Full Encrypted Bundle',
      description: `Restore full encrypted bundle "${file.name}"? Dry-run default will be enabled, approvals invalidated, and scheduler paused.`,
      confirmLabel: 'Restore Full Bundle',
    });
  };

  const handleRunDailyWindow = async () => {
    setBusy(true);
    setOpsErr('');
    try {
      const res = await api.runDailyWindow();
      await onRefresh();
      setOpsMsg(
        res.briefing_id
          ? 'Daily briefing #' + String(res.briefing_id) + ' · ' + String(res.briefing_status)
          : 'Daily run · ' + String(res.briefing_status),
      );
    } catch (err) {
      setOpsErr(err instanceof Error ? err.message : 'Daily window trigger failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {opsErr && (
        <div className="banner banner-error" role="alert">
          {opsErr}
        </div>
      )}
      {opsMsg && (
        <div className="banner banner-info" role="status">
          {opsMsg}
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Safety &amp; Spending Protection</h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              CareerOS never sends emails, submits forms, or spends money without your direct confirmation.
            </p>
          </div>
          <span className="badge badge-live">
            <ShieldCheck size={14} /> Practice Mode: {status.dry_run_default ? 'ON (Safe)' : 'OFF'}
          </span>
        </div>
        <div className="grid-3">
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Submission Lock</div>
            <div style={{ fontWeight: 650 }}>
              {status.dry_run_default ? 'Always asks first (Dry-Run)' : 'Manual confirmation'}
            </div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Clock / Schedule Zone</div>
            <div style={{ fontWeight: 650 }}>{status.timezone} (IST)</div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Monthly API Spend Limit</div>
            <div style={{ fontWeight: 650 }}>
              ${status.monthly_budget_usd.toFixed(2)} {status.monthly_budget_usd === 0 ? '(Free only)' : ''}
            </div>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <CalendarClock size={16} style={{ verticalAlign: 'middle' }} /> Daily Auto-Search Schedule (IST)
            </h3>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
              {hosted
                ? 'Searches run while the server is awake. Free Render services sleep when idle. Use the Windows schedule for daily searches while your PC is awake. The two workspaces are separate.'
                : 'Searches run at your chosen time in India Standard Time while CareerOS is running on your computer.'}
            </p>
          </div>
          <span className={`badge ${scheduleActive ? 'badge-live' : 'badge-neutral'}`}>
            {scheduleActive ? 'Auto-search On' : 'Auto-search Off'}
          </span>
        </div>
        <form
          className="filter-grid"
          style={{ marginBottom: '12px' }}
          onSubmit={(e) => {
            e.preventDefault();
            void toggle(
              scheduleActive,
              !!profile?.preferences.notifications_enabled,
              Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>,
            );
          }}
        >
          <label className="field">
            Job Search Time (IST)
            <input
              name="discovery"
              type="time"
              required
              defaultValue={clockTime(profile?.preferences.cron_discovery)}
            />
          </label>
          <label className="field">
            Overview Ready Time (IST)
            <input
              name="briefing"
              type="time"
              required
              defaultValue={clockTime(profile?.preferences.cron_briefing)}
            />
          </label>
          <label className="field">
            {hosted ? 'If Server Was Asleep' : 'If Computer Was Off'}
            <select name="missed" defaultValue={profile?.preferences.missed_run_policy}>
              <option value="run_once_on_startup">Catch up once when opened</option>
              <option value="skip_until_next_window">Wait until tomorrow</option>
            </select>
          </label>
          <button className="btn" disabled={busy}>
            Save Schedule
          </button>
        </form>
        <div className="actions">
          <label className="check">
            <input
              type="checkbox"
              checked={scheduleActive}
              disabled={busy}
              onChange={(e) =>
                void toggle(e.target.checked, !!profile?.preferences.notifications_enabled)
              }
            />
            Enable daily auto-search
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={!!profile?.preferences.notifications_enabled}
              disabled={busy}
              onChange={(e) => void toggle(scheduleActive, e.target.checked)}
            />
            Show new-job alerts
          </label>
          <small>
            {scheduler.next_run_time
              ? 'Next scheduled search: ' + String(scheduler.next_run_time)
              : 'Auto-search is currently paused'}
          </small>
        </div>
        <div className="actions" style={{ marginTop: '12px' }}>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void handleRunDailyWindow()}
          >
            <Play size={14} /> Run Today&apos;s Search Now
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() =>
              void toggle(false, !!profile?.preferences.notifications_enabled).then(async () => {
                setScheduler(await api.pauseScheduler());
                setOpsMsg('Auto-search paused safely.');
              })
            }
          >
            Pause Auto-Search
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() =>
              void api
                .resumeScheduler()
                .then(async (s) => {
                  setScheduler(s);
                  await onRefresh();
                  setOpsMsg('Auto-search resumed cleanly.');
                })
                .catch((e) => setOpsErr(String(e)))
            }
          >
            Resume Auto-Search
          </button>
        </div>
        {Array.isArray(scheduler.windows_ist) && scheduler.windows_ist.length > 0 && (
          <div style={{ marginTop: '10px', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            <strong>Daily Checkpoints (IST):</strong> {(scheduler.windows_ist as string[]).join(' · ')}
          </div>
        )}
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '6px' }}>
          Backups &amp; Recovery
        </h3>
        <p style={{ margin: '0 0 12px', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
          Both downloads are encrypted ZIP backups. Restoring a backup pauses auto-search until you
          confirm your settings.
          {hosted && ' Download a full backup before a database expires. Keep the original encryption key private and available for recovery.'}
        </p>
        <div className="grid-2">
          <div style={{ padding: '12px', background: 'var(--surface-muted)', borderRadius: '10px' }}>
            <strong style={{ display: 'block', marginBottom: '8px', fontSize: '0.9rem' }}>
              Download Backup
            </strong>
            <div className="actions">
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void handleBackupDownload()}
              >
                <Download size={14} /> Profile Backup (.zip)
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void handleFullBackupDownload()}
              >
                <Download size={14} /> Full Workspace &amp; Files (.zip)
              </button>
            </div>
          </div>
          <div style={{ padding: '12px', background: 'var(--surface-muted)', borderRadius: '10px' }}>
            <strong style={{ display: 'block', marginBottom: '8px', fontSize: '0.9rem' }}>
              Restore from File
            </strong>
            <div className="actions">
              <label className="btn" style={{ cursor: 'pointer' }}>
                <Upload size={14} /> Restore Profile (.json/.zip)
                <input
                  type="file"
                  accept=".json,.zip"
                  onChange={handleRestoreFile}
                  className="file-input"
                  disabled={busy}
                />
              </label>
              <label className="btn" style={{ cursor: 'pointer' }}>
                <Upload size={14} /> Restore Full Backup (.zip)
                <input
                  type="file"
                  accept=".zip"
                  onChange={handleFullRestoreFile}
                  className="file-input"
                  disabled={busy}
                />
              </label>
            </div>
          </div>
        </div>
        <div
          style={{
            marginTop: '14px',
            padding: '12px',
            borderRadius: '10px',
            border: '1px solid #fecaca',
            background: 'var(--danger-soft)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '10px',
            flexWrap: 'wrap',
          }}
        >
          <span style={{ fontSize: '0.85rem', color: '#7f1d1d' }}>
            <strong>Emergency Stop:</strong> Immediately halts any running background job searches.
          </span>
          <button
            type="button"
            className="btn btn-danger"
            disabled={busy}
            onClick={() =>
              void api
                .killSwitch()
                .then(async (res) => {
                  setScheduler(res);
                  await onRefresh();
                  setOpsMsg(`Emergency stop triggered (released ${String(res.cleared_leases)} active task(s)).`);
                })
                .catch((e) => setOpsErr(String(e)))
            }
          >
            Stop Active Tasks
          </button>
        </div>
      </section>

      <section className="card">
        <h3 className="card-title">Smart Features &amp; Daily Usage</h3>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.88rem' }}>
          {String(scheduler.requests_today ?? '…')} / {String(scheduler.request_cap ?? '…')} free daily
          search requests used · ${String(scheduler.monthly_spend ?? '0')} spent this month
        </p>

        <div className="actions" style={{ marginTop: 8 }}>
          {(
            [
              ['daily_decision_brief', "Today's Quick Picks"],
              ['learning_loop', 'Smart Match Weight Tuning'],
              ['interview_brief', 'Evidence-Backed Interview Prep'],
            ] as const
          ).map(([key, label]) => (
            <label className="check" key={key}>
              <input
                type="checkbox"
                checked={Boolean(features[key])}
                disabled={busy}
                onChange={(e) =>
                  void api
                    .updateFeatures({ [key]: e.target.checked })
                    .then((next) => {
                      setFeatures(next);
                      setOpsMsg(`Updated ${label}: ${e.target.checked ? 'On' : 'Off'}.`);
                    })
                    .catch((err) => setOpsErr(String(err)))
                }
              />
              {label}
            </label>
          ))}
        </div>
        {features.learning_loop && (
          <div style={{ marginTop: 10, padding: '10px 12px', background: 'var(--surface-muted)', borderRadius: '8px' }}>
            <div className="actions">
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() =>
                  void api
                    .getLearningSuggestion()
                    .then(setLearning)
                    .catch((e) => setOpsErr(String(e)))
                }
              >
                Check Suggested Priorities
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() =>
                  void api
                    .resetLearningWeights()
                    .then(async () => {
                      await onRefresh();
                      setOpsMsg('Reset matching weights to default DS/ML preset.');
                    })
                    .catch((e) => setOpsErr(String(e)))
                }
              >
                Reset to Default Priorities
              </button>
            </div>
            {learning && (
              <div style={{ fontSize: '0.82rem', marginTop: 8 }}>
                Feedback samples: {String(learning.sample_size)} ({String(learning.uncertainty)}) · Note:{' '}
                {((learning.rationale as string[]) || []).join(' ')}
                {Boolean(learning.enabled) && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ marginLeft: 8 }}
                    onClick={() =>
                      void api
                        .applyLearningWeights()
                        .then(async () => {
                          await onRefresh();
                          setOpsMsg('Applied updated match priorities.');
                        })
                        .catch((e) => setOpsErr(String(e)))
                    }
                  >
                    Apply Suggestion
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        <details style={{ marginTop: 14 }}>
          <summary>Advanced System &amp; Connection Diagnostics</summary>
          <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
            Workspace database: <strong>{status.database_dialect}</strong> · External integrations configured:
          </p>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: 12 }}>
            {Object.entries(status.capabilities).map(([k, enabled]) => (
              <span key={k} className={`badge ${enabled ? 'badge-live' : 'badge-neutral'}`}>
                {k === 'gmail' || k === 'calendar' || k === 'google_oauth'
                  ? (k === 'google_oauth' ? 'Google Client' : k === 'gmail' ? 'Gmail' : 'Calendar')
                    + (enabled ? ' · Ready' : ' · Off')
                  : k + (enabled ? ' · Configured' : ' · Not set')}
              </span>
            ))}
          </div>
          <details style={{ marginBottom: 8 }}>
            <summary>7-day auto-search history (IST)</summary>
            <ul>
              {((insights.daily_history as DailyRun[]) || []).map((run) => (
                <li key={run.day}>
                  <strong>{run.day}</strong> · {run.status}
                  {run.windows > 1 && <strong> · Check duplicate runs</strong>}
                  {run.sources_read > 0 && (
                    <> · {run.sources_successful}/{run.sources_read} sources · {run.new_listings} new</>
                  )}
                  {run.briefing && <> · Overview {run.briefing}</>}
                </li>
              ))}
            </ul>
          </details>
          <details>
            <summary>Top job sources · last 7 days</summary>
            <ol>
              {((insights.top_yield_sources as { name: string; yield_count: number }[]) || []).map((s) => (
                <li key={s.name}>
                  {s.name} · {s.yield_count} jobs
                </li>
              ))}
            </ol>
          </details>
        </details>
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>
          Recent Activity &amp; Security Log
        </h3>
        {auditEvents.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', margin: 0 }}>No activity recorded yet.</p>
        ) : (
          <div tabIndex={0} aria-label="Audit events" role="region" style={{ overflowX: 'auto' }}>
            <table
              className="audit-table"
              style={{
                width: '100%',
                borderCollapse: 'collapse',
                fontSize: '0.85rem',
              }}
            >
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--border)' }}>
                  <th style={{ padding: '6px' }}>Event</th>
                  <th style={{ padding: '6px' }}>Actor</th>
                  <th style={{ padding: '6px' }}>Action</th>
                  <th style={{ padding: '6px' }}>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {auditEvents.map((ev, idx) => (
                  <tr key={idx} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td data-label="Event" style={{ padding: '6px', textTransform: 'capitalize' }}>
                      {String(ev.event_type || '').replaceAll('_', ' ')}
                    </td>
                    <td data-label="Actor" style={{ padding: '6px', textTransform: 'capitalize' }}>
                      {String(ev.actor || '').replaceAll('_', ' ')}
                    </td>
                    <td data-label="Action" style={{ padding: '6px', textTransform: 'capitalize' }}>
                      {String(ev.action || '').replaceAll('_', ' ')}
                    </td>
                    <td data-label="Outcome" style={{ padding: '6px', textTransform: 'capitalize' }}>
                      {String(ev.outcome || '').replaceAll('_', ' ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <ConfirmDialog
        open={Boolean(restoreConfirm)}
        title={restoreConfirm?.title ?? ''}
        description={restoreConfirm?.description ?? ''}
        confirmLabel={restoreConfirm?.confirmLabel ?? 'Restore'}
        tone="danger"
        onCancel={() => setRestoreConfirm(null)}
        onConfirm={async () => {
          const pending = restoreConfirm;
          setRestoreConfirm(null);
          if (pending) await executeRestore(pending);
        }}
      />
    </div>
  );
};
