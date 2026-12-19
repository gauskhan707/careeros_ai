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
          <h2 className="card-title">Security, Privacy & Runtime Posture</h2>
          <span className="badge badge-live">
            <ShieldCheck size={14} /> Dry-Run Default: {status.dry_run_default ? 'ON' : 'OFF'}
          </span>
        </div>
        <div className="grid-3">
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Database Dialect</div>
            <div style={{ fontWeight: 650 }}>{status.database_dialect}</div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Timezone</div>
            <div style={{ fontWeight: 650 }}>{status.timezone}</div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Monthly Spend Cap</div>
            <div style={{ fontWeight: 650 }}>${status.monthly_budget_usd.toFixed(2)}</div>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <CalendarClock size={16} style={{ verticalAlign: 'middle' }} /> Daily IST Automation &
              Backup / Restore
            </h3>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
              Briefings are prepared on completion and checked at the selected time. Local automation
              runs only while your PC is awake and CareerOS is running.
            </p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          <form
            className="actions"
            style={{ width: '100%' }}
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
              Discovery (IST)
              <input
                name="discovery"
                type="time"
                required
                defaultValue={clockTime(profile?.preferences.cron_discovery)}
              />
            </label>
            <label className="field">
              Briefing check (IST)
              <input
                name="briefing"
                type="time"
                required
                defaultValue={clockTime(profile?.preferences.cron_briefing)}
              />
            </label>
            <label className="field">
              Missed search
              <select name="missed" defaultValue={profile?.preferences.missed_run_policy}>
                <option value="run_once_on_startup">Catch up once on startup</option>
                <option value="skip_until_next_window">Wait until the next day</option>
              </select>
            </label>
            <button className="btn" disabled={busy}>
              Save schedule
            </button>
          </form>
          <label className="check">
            <input
              type="checkbox"
              checked={scheduleActive}
              disabled={busy}
              onChange={(e) =>
                void toggle(e.target.checked, !!profile?.preferences.notifications_enabled)
              }
            />
            Daily schedule
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={!!profile?.preferences.notifications_enabled}
              disabled={busy}
              onChange={(e) => void toggle(scheduleActive, e.target.checked)}
            />
            In-app alerts
          </label>
          <small>
            {scheduler.next_run_time
              ? 'Next discovery · ' + String(scheduler.next_run_time)
              : 'Schedule stopped'}
          </small>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void handleRunDailyWindow()}
          >
            <Play size={14} /> Run Today's Window Now
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => void handleBackupDownload()}
          >
            <Download size={14} /> Encrypted profile backup (.zip)
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => void handleFullBackupDownload()}
          >
            <Download size={14} /> Encrypted profile, applications &amp; files (.zip)
          </button>
          <label className="btn" style={{ cursor: 'pointer' }}>
            <Upload size={14} /> Restore JSON or encrypted ZIP
            <input
              type="file"
              accept=".json,.zip"
              onChange={handleRestoreFile}
              className="file-input"
              disabled={busy}
            />
          </label>
          <label className="btn" style={{ cursor: 'pointer' }}>
            <Upload size={14} /> Restore Full Encrypted Bundle (.zip)
            <input
              type="file"
              accept=".zip"
              onChange={handleFullRestoreFile}
              className="file-input"
              disabled={busy}
            />
          </label>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() =>
              void toggle(false, !!profile?.preferences.notifications_enabled).then(async () => {
                setScheduler(await api.pauseScheduler());
                setOpsMsg('Scheduler paused safely.');
              })
            }
          >
            Pause Scheduler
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
                  setOpsMsg('Scheduler resumed cleanly.');
                })
                .catch((e) => setOpsErr(String(e)))
            }
          >
            Resume Scheduler
          </button>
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
                  setOpsMsg(`Kill switch triggered (released ${String(res.cleared_leases)} lease(s)).`);
                })
                .catch((e) => setOpsErr(String(e)))
            }
          >
            Kill Switch (Stop Active Runs)
          </button>
        </div>
        {Array.isArray(scheduler.windows_ist) && scheduler.windows_ist.length > 0 && (
          <div style={{ marginTop: '8px', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            <strong>IST Windows:</strong> {(scheduler.windows_ist as string[]).join(' · ')}
          </div>
        )}
        <small>
          Both backup downloads are encrypted. Keep your recovery key separate.
          Restoring a bundle pauses scheduling and invalidates earlier approvals.
        </small>
      </section>

      <section className="card">
        <h3 className="card-title">Usage & coverage</h3>
        <p>
          {String(scheduler.requests_today ?? '…')} / {String(scheduler.request_cap ?? '…')} discovery
          requests used or reserved today · USD {String(scheduler.monthly_spend ?? '…')} spent this month
        </p>
        <details>
          <summary>Daily searches and briefings · last 7 days (IST)</summary>
          <p>Only the main daily search appears here. New listings still need eligibility checks.</p>
          <ul>
            {((insights.daily_history as DailyRun[]) || []).map((run) => (
              <li key={run.day}>
                <strong>{run.day}</strong> · {run.status}
                {run.windows > 1 && <strong> · Check duplicate runs</strong>}
                {run.sources_read > 0 && (
                  <> · {run.sources_successful}/{run.sources_read} feeds succeeded · {run.new_listings} new</>
                )}
                {run.briefing && <> · Briefing {run.briefing}</>}
              </li>
            ))}
          </ul>
        </details>
        <details>
          <summary>New listings by source · last 7 days</summary>
          <ol>
            {((insights.top_yield_sources as { name: string; yield_count: number }[]) || []).map((s) => (
              <li key={s.name}>
                {s.name} · {s.yield_count}
              </li>
            ))}
          </ol>
        </details>
        <h3 className="card-title" style={{ marginTop: 16 }}>
          Credential availability
        </h3>
        <p>
          These settings show configured credentials. Test Gmail separately in Interviews & Comms.
          Metered searches require review.
        </p>
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {Object.entries(status.capabilities).map(([k, enabled]) => (
            <span key={k} className={`badge ${enabled ? 'badge-live' : 'badge-neutral'}`}>
              {k === 'gmail' || k === 'calendar' || k === 'google_oauth'
                ? (k === 'google_oauth' ? 'Google client' : k === 'gmail' ? 'Gmail' : 'Calendar')
                  + (enabled ? ' · Configured' : ' · Off')
                : k + (enabled ? ' · Key present' : ' · No key')}
            </span>
          ))}
        </div>

        <h3 className="card-title" style={{ marginTop: 16 }}>
          Switchable Product Improvements (F01–F03 · Default OFF)
        </h3>
        <div className="actions" style={{ marginTop: 8 }}>
          {(
            [
              ['daily_decision_brief', 'F01 Daily Decision Brief'],
              ['learning_loop', 'F02 Learning Weight Suggestions'],
              ['interview_brief', 'F03 Traceable Interview Brief'],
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
                      setOpsMsg(`Updated ${label}: ${e.target.checked ? 'Enabled' : 'Disabled'}.`);
                    })
                    .catch((err) => setOpsErr(String(err)))
                }
              />
              {label}
            </label>
          ))}
        </div>
        {features.learning_loop && (
          <div style={{ marginTop: 8, padding: '8px 10px', background: 'var(--surface-muted)', borderRadius: '8px' }}>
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
                Inspect Calibrated Weights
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
                Reset Weights
              </button>
            </div>
            {learning && (
              <div style={{ fontSize: '0.8rem', marginTop: 6 }}>
                Samples: {String(learning.sample_size)} ({String(learning.uncertainty)}) · Rationale:{' '}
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
                          setOpsMsg('Applied calibrated weights (hard constraints preserved).');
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
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>
          Recent Redacted Audit Events
        </h3>
        {auditEvents.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', margin: 0 }}>No audit events recorded yet.</p>
        ) : (
          <div tabIndex={0} aria-label="Audit events" role="region" style={{ overflowX: 'auto' }}>
            <table
              style={{
                width: '100%',
                minWidth: '520px',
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
                    <td style={{ padding: '6px' }}>{String(ev.event_type || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.actor || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.action || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.outcome || '')}</td>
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
