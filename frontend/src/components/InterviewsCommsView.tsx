import React, { useEffect, useState } from 'react';
import { Calendar, Link2, Mail, PauseCircle, PlayCircle, RefreshCw, Send, Shield, Trash2 } from 'lucide-react';
import { api } from '../api';
import type { ApplicationData, CommunicationData, OAuthConnectionData } from '../types';
import { ConfirmDialog } from './ConfirmDialog';

function googleTime(value: string) {
  return new Date(value).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  }) + ' IST';
}

interface Props {
  applications: ApplicationData[];
  communications: CommunicationData[];
  onRefresh: () => Promise<void>;
}

export const InterviewsCommsView: React.FC<Props> = ({ applications, communications, onRefresh }) => {
  const [selectedAppId, setSelectedAppId] = useState<number>(applications[0]?.id ?? 0);
  const [roundName, setRoundName] = useState('Technical Screening');
  const [inboundSubj, setInboundSubj] = useState('');
  const [inboundFrom, setInboundFrom] = useState('');
  const [inboundBody, setInboundBody] = useState('');
  const [outTo, setOutTo] = useState('');
  const [outSubj, setOutSubj] = useState('');
  const [outBody, setOutBody] = useState('');
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  const [when, setWhen] = useState('');
  const [sourceTz, setSourceTz] = useState('Asia/Kolkata');
  const [isPractice, setIsPractice] = useState(true);
  const [oauthState, setOauthState] = useState<{
    google_client_configured: boolean;
    web_client_required: boolean;
    redirect_uri: string;
    connections: OAuthConnectionData[];
  } | null>(null);
  const [oauthStartInfo, setOauthStartInfo] = useState<Record<string, unknown> | null>(null);
  const [traceableBrief, setTraceableBrief] = useState<Record<string, unknown> | null>(null);
  const [preview, setPreview] = useState<Array<Record<string, string>> | null>(null);
  const [timelineFilter, setTimelineFilter] = useState<'all' | 'interviews' | 'messages'>('all');
  const [busy, setBusy] = useState(false);
  const [remove, setRemove] = useState<OAuthConnectionData | null>(null);
  const inboxes = (oauthState?.connections ?? []).filter(c =>
    c.status === 'connected' && c.service === 'gmail' && c.account_email && !c.sync_paused);
  const sharedInbox = new Set(inboxes.map(c => c.account_email.toLowerCase())).size < inboxes.length;

  const loadOAuth = async () => {
    try {
      setOauthState(await api.getGoogleOAuthStatus());
    } catch {
      // keep UI clean when endpoint unavailable in isolated component test
    }
  };
  useEffect(() => {
    void loadOAuth();
    const refresh = () => { void loadOAuth(); };
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, []);

  const signInUrl = typeof oauthStartInfo?.authorization_url === 'string' &&
    oauthStartInfo.authorization_url.startsWith('https://accounts.google.com/o/oauth2/v2/auth?')
    ? oauthStartInfo.authorization_url : null;

  const action = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setMsg('');
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const activeAppId = selectedAppId || applications[0]?.id || 0;

  const handleScheduleInterview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAppId) return;
    setError('');
    try {
      await api.scheduleInterview(activeAppId, {
        round_name: roundName,
        mode: 'video',
        scheduled_at: when ? new Date(when).toISOString() : undefined,
        is_practice: when ? isPractice : true,
        source_timezone: sourceTz,
      });
      await onRefresh();
      setMsg('Interview prep saved locally. No invitations sent.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to schedule interview');
    }
  };

  const handleIngestInbound = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      const res = await api.ingestInboundComm({
        subject: inboundSubj,
        counterparty: inboundFrom,
        body_text: inboundBody,
      });
      setInboundSubj('');
      setInboundFrom('');
      setInboundBody('');
      await onRefresh();
      setMsg(
        `Logged inbound message (matched application: ${String(res.matched_application_id ?? 'unmatched')}).`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to ingest message');
    }
  };

  const handleOutreach = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAppId) return;
    setError('');
    try {
      const req = await api.requestOutreachApproval(activeAppId, {
        recipient: outTo,
        subject: outSubj,
        body: outBody,
      });
      setMsg(`Created approval-gated outreach draft (#${String(req.communication_id)}). Dry run only.`);
      setOutTo('');
      setOutSubj('');
      setOutBody('');
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Outreach request failed');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}
      {msg && (
        <div className="banner banner-info" role="status">
          {msg}
        </div>
      )}

      <section className="card" aria-labelledby="oauth-heading">
        <div className="card-header">
          <div>
            <h2 id="oauth-heading" className="card-title">
              <Shield size={16} style={{ verticalAlign: 'middle' }} /> Connected Google Accounts
            </h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.84rem' }}>
              Connect Gmail and Calendar in read-only mode to spot recruiter replies and interview invites.
              Syncs only run when you click Sync — CareerOS never sends emails or accepts invites for you.
            </p>
          </div>
          <span className={`badge ${oauthState?.google_client_configured ? 'badge-live' : 'badge-warn'}`}>
            {oauthState?.google_client_configured ? 'Google client ready' : 'Setup required'}
          </span>
        </div>
        {oauthState?.web_client_required && !oauthState.google_client_configured && (
          <div className="banner banner-info">
            <div>
              <strong>Gmail on this server is optional.</strong>
              <p>Your computer’s Google connection stays on your computer. To connect here, create a Web application in{' '}
                <a href="https://console.cloud.google.com/auth/clients" target="_blank" rel="noopener noreferrer">
                  Google Cloud
                </a>, enable the Gmail API and register this exact redirect address.</p>
              <code style={{ overflowWrap: 'anywhere' }}>{oauthState.redirect_uri}</code>
              <p>Save <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> privately in your server’s environment settings. Then sign in here.</p>
            </div>
          </div>
        )}
        {oauthState && !oauthState.web_client_required && !oauthState.google_client_configured && (
          <div className="form-group">
            <p>
              Enable the <a href="https://console.cloud.google.com/apis/library/gmail.googleapis.com"
                target="_blank" rel="noopener noreferrer">Gmail API</a> and add your test account in
              Google Auth Platform. Download a Desktop app JSON file from{' '}
              <a href="https://console.cloud.google.com/auth/clients" target="_blank" rel="noopener noreferrer">
                Google clients
              </a>. CareerOS saves the client details encrypted on this PC. Sign-in is a separate step.
            </p>
            <label htmlFor="google-client-import">Choose Google Desktop client JSON</label>
            <input id="google-client-import" type="file" accept=".json,application/json" disabled={busy}
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = '';
                if (!file) return;
                void action(async () => {
                  if (file.size > 16384) throw new Error('Choose a Google Desktop app JSON under 16 KiB.');
                  await api.importGoogleDesktopClient(file);
                  await loadOAuth();
                  setMsg('Client saved. Choose Gmail Metadata for the smallest permission request.');
                });
              }}
            />
          </div>
        )}
        <div className="actions">
          <button
            type="button"
            className="btn"
            disabled={busy || !oauthState?.google_client_configured}
            onClick={() =>
              void action(async () => {
                setOauthStartInfo(await api.startGoogleOAuth('gmail_metadata'));
                await loadOAuth();
              })
            }
          >
            Connect Gmail Metadata (Minimal)
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy || !oauthState?.google_client_configured}
            onClick={() =>
              void action(async () => {
                setOauthStartInfo(await api.startGoogleOAuth('gmail_readonly'));
                await loadOAuth();
              })
            }
          >
            Connect Gmail Read-Only
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy || !oauthState?.google_client_configured}
            onClick={() =>
              void action(async () => {
                setOauthStartInfo(await api.startGoogleOAuth('calendar_readonly'));
                await loadOAuth();
              })
            }
          >
            Connect Calendar Read-Only
          </button>
        </div>
        {oauthStartInfo && (
          <div style={{ marginTop: '8px', fontSize: '0.82rem', padding: '8px', background: 'var(--surface-muted)', borderRadius: '8px' }}>
            <strong>Scope Note:</strong> {String(oauthStartInfo.tradeoff_note || '')}
            <div style={{ wordBreak: 'break-all', marginTop: '4px' }}>
              {oauthStartInfo.requires_live_credentials || !signInUrl
                ? 'Configure GOOGLE_CLIENT_ID in your local settings before signing in.'
                : oauthState?.connections.some((c) => c.id === oauthStartInfo.connection_id && c.status === 'pending') && (
                  <a className="btn btn-primary" href={signInUrl} target="_blank" rel="noopener noreferrer">
                    Continue to Google
                  </a>
                )}
            </div>
          </div>
        )}
        {sharedInbox && (
          <p>The same inbox is connected twice. Choose one Sync Gmail button per check. Use
            headers only for more privacy, or read-only for details from recruiting messages.</p>
        )}
        {(oauthState?.connections || []).length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginTop: '10px' }}>
            {(oauthState?.connections || []).map((conn) => (
              <div
                key={conn.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '8px',
                  border: '1px solid var(--border)',
                  borderRadius: '8px',
                  padding: '8px 10px',
                  fontSize: '0.82rem',
                }}
              >
                <div>
                  <strong>
                    {conn.scope_mode === 'gmail_metadata' ? 'Gmail · headers only'
                      : conn.scope_mode === 'gmail_readonly' ? 'Gmail · read-only' : 'Calendar · read-only'}
                    {' '}#{conn.id}
                  </strong>{' '}
                  · <span className="badge badge-neutral">{conn.sync_paused && conn.status === 'paused'
                    ? 'Paused' : conn.status === 'connected' ? 'Signed in' : conn.status.replaceAll('_', ' ')}</span>
                  {conn.status === 'connected' && <>
                    {conn.last_verified_at && <div>Access verified · {googleTime(conn.last_verified_at)}</div>}
                    {conn.last_renewed_at && <div>Access renewed · {googleTime(conn.last_renewed_at)}</div>}
                    {conn.last_synced_at ? <div>Last sync · {googleTime(conn.last_synced_at)}</div>
                      : <div>No successful sync yet</div>}
                    {conn.last_sync_counts && (
                      <div>{conn.last_sync_counts.fetched} checked · {conn.last_sync_counts.ingested} saved
                        {' '}· {conn.last_sync_counts.deduped} duplicates</div>
                    )}
                  </>}
                  {conn.more_pending && ' · More messages available'}
                  {conn.status === 'paused' && !conn.has_access_token && ' · Sign in again to resume'}
                </div>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {conn.status === 'connected' && conn.service === 'gmail' && (
                    <button type="button" className="btn" disabled={busy}
                      onClick={() => void action(async () => {
                        const result = await api.verifyGmailConnection(conn.id);
                        setMsg(result.verified ? 'Gmail verified. No messages were read.' : 'Gmail is unverified.');
                        await loadOAuth();
                      })}>
                      Test Gmail connection
                    </button>
                  )}
                  {conn.status === 'connected' && conn.service === 'gmail' && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          const res = await api.syncGmailConnection(conn.id);
                          await onRefresh();
                          await loadOAuth();
                          setMsg(`Checked ${String(res.fetched)} messages. Saved ${String(res.ingested)} and skipped ${String(res.deduped)} duplicates.${res.more_pending ? ' Sync again for the next batch.' : ''}`);
                        })
                      }
                    >
                      <RefreshCw size={13} /> Sync Gmail
                    </button>
                  )}
                  {conn.status === 'connected' && conn.service === 'calendar' && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          const res = await api.syncCalendarConnection(conn.id);
                          await onRefresh();
                          await loadOAuth();
                          setMsg(`Read Calendar (no auto-RSVP): ${String(res.events_count)} interview events.`);
                        })
                      }
                    >
                      <RefreshCw size={13} /> Sync Calendar
                    </button>
                  )}
                  {conn.has_access_token && ['connected', 'paused'].includes(conn.status) && (
                    <button
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          await api.pauseGoogleOAuth(conn.id, !conn.sync_paused);
                          await loadOAuth();
                        })
                      }
                    >
                      {conn.sync_paused ? <PlayCircle size={13} /> : <PauseCircle size={13} />}{' '}
                      {conn.sync_paused ? 'Resume' : 'Pause'}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={busy}
                    onClick={() => setRemove(conn)}
                  >
                    <Trash2 size={13} /> Disconnect
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <ConfirmDialog open={remove !== null} title="Disconnect Google access?"
        description="This removes the selected local credentials and asks Google to revoke access. Other connections for the same account may need to sign in again. Choose Pause to stop syncing without disconnecting."
        confirmLabel="Disconnect access" tone="danger" onCancel={() => setRemove(null)}
        onConfirm={async () => {
          if (!remove) return;
          await action(async () => {
            const result = await api.revokeGoogleOAuth(remove.id, true);
            await loadOAuth();
            setMsg(result.remote_revoked
              ? 'Google access revoked and local credentials removed.'
              : 'Local credentials removed. Check connected apps in your Google account to confirm revocation.');
          });
          setRemove(null);
        }}
      />
      <details className="card">
        <summary>Advanced: Test Server Token Previews</summary>
        <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
          For manual developer tokens configured in environment settings only. Most users should use
          Connected Google Accounts above.
        </p>
        <div className="actions">
          {(['gmail', 'calendar'] as const).map((service) => (
            <button
              key={service}
              className="btn"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  setPreview(null);
                  setPreview(await api.previewGoogle(service));
                })
              }
            >
              Read {service === 'gmail' ? 'Gmail headers' : 'calendar events'}
            </button>
          ))}
          {preview && (
            <button className="btn" onClick={() => setPreview(null)}>
              Clear preview
            </button>
          )}
        </div>
        {preview && <pre tabIndex={0}>{JSON.stringify(preview, null, 2)}</pre>}
      </details>
      <div className="grid-2">
        <section className="card">
          <h2 className="card-title" style={{ marginBottom: '10px' }}>
            <Calendar size={16} style={{ verticalAlign: 'middle' }} /> Interview Prep Planner
          </h2>
          {applications.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>
              Shortlist an application first to schedule interview prep.
            </p>
          ) : (
            <form
              onSubmit={handleScheduleInterview}
              style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}
            >
              <div className="field">
                <label htmlFor="iv-app">Application</label>
                <select
                  id="iv-app"
                  value={activeAppId}
                  onChange={(e) => setSelectedAppId(Number(e.target.value))}
                >
                  {applications.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.job_title} — {a.employer_name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="iv-round">Round Name</label>
                <input
                  id="iv-round"
                  value={roundName}
                  onChange={(e) => setRoundName(e.target.value)}
                  required
                />
              </div>
              <label className="field">
                Interview time (optional, local)
                <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
              </label>
              <div className="grid-2">
                <label className="field">
                  Invite timezone (converted to IST)
                  <select value={sourceTz} onChange={(e) => setSourceTz(e.target.value)}>
                    <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
                    <option value="America/New_York">America/New_York (ET)</option>
                    <option value="Europe/London">Europe/London (UK)</option>
                    <option value="Europe/Berlin">Europe/Berlin (CET)</option>
                    <option value="UTC">UTC</option>
                  </select>
                </label>
                <label className="check" style={{ alignSelf: 'end' }}>
                  <input
                    type="checkbox"
                    checked={when ? isPractice : true}
                    onChange={(e) => setIsPractice(e.target.checked)}
                  />
                  Practice Prep Only (never mark confirmed)
                </label>
              </div>
              <button type="submit" className="btn btn-primary">
                Generate Interview Brief
              </button>
            </form>
          )}
        </section>

        <section className="card">
          <h2 className="card-title" style={{ marginBottom: '10px' }}>
            <Mail size={16} style={{ verticalAlign: 'middle' }} /> Log Email or Recruiter Note
          </h2>
          <form
            onSubmit={handleIngestInbound}
            style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}
          >
            <div className="field">
              <label htmlFor="in-from">Sender</label>
              <input
                id="in-from"
                required
                value={inboundFrom}
                onChange={(e) => setInboundFrom(e.target.value)}
                placeholder="recruiter@company.com"
              />
            </div>
            <div className="field">
              <label htmlFor="in-subj">Subject</label>
              <input
                id="in-subj"
                required
                value={inboundSubj}
                onChange={(e) => setInboundSubj(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="in-body">Email or Message Text</label>
              <textarea
                id="in-body"
                rows={2}
                required
                value={inboundBody}
                onChange={(e) => setInboundBody(e.target.value)}
              />
            </div>
            <button type="submit" className="btn">
              Match & Log Inbound Message
            </button>
          </form>
        </section>
      </div>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>
          <Send size={15} style={{ verticalAlign: 'middle' }} /> Draft Follow-Up Message (Practice Only)
        </h3>
        <p>
          {applications.length
            ? 'For ' +
              applications.find((a) => a.id === activeAppId)?.job_title +
              ' · Change application above. Dry run only.'
            : 'Shortlist a role to draft a message.'}
        </p>
        {applications.find((a) => a.id === activeAppId)?.outreach_draft && (
          <button
            className="btn"
            style={{ marginBottom: 14 }}
            onClick={() => {
              const app = applications.find((a) => a.id === activeAppId);
              if (app) {
                setOutBody(app.outreach_draft);
                setOutSubj('Question about ' + app.job_title);
              }
            }}
          >
            Use prepared introduction
          </button>
        )}
        {applications.length > 0 && (
          <form onSubmit={handleOutreach} className="grid-3">
            <div className="field">
              <label htmlFor="out-to">Recipient</label>
              <input
                id="out-to"
                type="email"
                required
                value={outTo}
                onChange={(e) => setOutTo(e.target.value)}
                placeholder="recruiter@company.com"
              />
            </div>
            <div className="field">
              <label htmlFor="out-subj">Subject</label>
              <input
                id="out-subj"
                required
                value={outSubj}
                onChange={(e) => setOutSubj(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="out-body">Draft Message</label>
              <textarea
                rows={4}
                id="out-body"
                required
                value={outBody}
                onChange={(e) => setOutBody(e.target.value)}
              />
            </div>
            <div>
              <button type="submit" className="btn btn-primary">
                Queue for Approval
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="card">
        <div className="card-header">
          <h3 className="card-title">Interviews &amp; Messages Timeline</h3>
          <div className="quick-chips" style={{ margin: 0 }}>
            {(
              [
                ['all', 'All Updates'],
                ['interviews', 'Interviews Only'],
                ['messages', 'Emails & Drafts Only'],
              ] as const
            ).map(([val, lbl]) => (
              <button
                key={val}
                type="button"
                className={`chip-btn ${timelineFilter === val ? 'selected' : ''}`}
                onClick={() => setTimelineFilter(val)}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>
        {timelineFilter !== 'messages' &&
          applications
            .flatMap((a) => a.interviews)
            .map((iv) => (
            <div
              key={iv.id}
              style={{
                padding: '10px',
                border: '1px solid var(--border)',
                borderRadius: '8px',
                marginBottom: '8px',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '6px' }}>
                <div>
                  <strong>{iv.round_name}</strong> ({iv.mode}) ·{' '}
                  {iv.scheduled_at ? new Date(iv.scheduled_at).toLocaleString() : 'Practice only'}
                  {iv.scheduled_at_ist ? ` (${iv.scheduled_at_ist})` : ''}
                </div>
                <span className={`badge ${iv.is_practice ? 'badge-warn' : 'badge-live'}`}>
                  {iv.is_practice ? 'PRACTICE SESSION' : `CONFIRMED (${iv.invite_status || 'confirmed'})`}
                </span>
              </div>
              <p>
                {String(iv.prep_brief?.role ?? '')} · {String(iv.prep_brief?.employer ?? '')}
              </p>
              <ul>
                {((iv.prep_brief?.checklist as string[]) || []).map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
              <div style={{ fontSize: '0.84rem', marginTop: '4px' }}>
                <strong>Topics:</strong> {((iv.prep_brief?.key_topics as string[]) || []).join(', ')}
              </div>
              <ul style={{ paddingLeft: '18px', margin: '6px 0 0', fontSize: '0.82rem' }}>
                {iv.mock_questions.map((q, idx) => (
                  <li key={idx}>{q.question}</li>
                ))}
              </ul>
              {!iv.is_practice && (
                <button
                  type="button"
                  className="btn"
                  style={{ marginTop: '6px' }}
                  onClick={() =>
                    void action(async () => {
                      setTraceableBrief(await api.getTraceableInterviewBrief(iv.id));
                    })
                  }
                >
                  Load Interview Prep Evidence
                </button>
              )}
            </div>
          ))}
        {traceableBrief && (
          <pre tabIndex={0} style={{ fontSize: '0.78rem', background: 'var(--surface-muted)', padding: '10px', borderRadius: '8px' }}>
            {JSON.stringify(traceableBrief, null, 2)}
          </pre>
        )}
        {communications.length > 0 && timelineFilter !== 'interviews' &&
          communications.map((c) => (
          <div
            key={c.id}
            style={{
              padding: '10px',
              border: '1px solid var(--border)',
              borderRadius: '8px',
              marginBottom: '8px',
              fontSize: '0.85rem',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' }}>
              <span>
                <strong>
                  [{c.direction === 'inbound' ? 'Received' : 'Draft'}] {c.subject}
                </strong>{' '}
                — {c.counterparty}
              </span>
              <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                {c.classification && c.classification !== 'unclassified' && (
                  <span className="badge badge-neutral" style={{ textTransform: 'capitalize' }}>
                    {c.classification.replaceAll('_', ' ')} ({Math.round((c.classification_confidence ?? 0) * 100)}%)
                  </span>
                )}
                {c.linkage_method && (
                  <span className="badge badge-neutral">Matched: {c.linkage_method.replaceAll('_', ' ')}</span>
                )}
                <span className="badge badge-neutral" style={{ textTransform: 'capitalize' }}>
                  {c.status.replaceAll('_', ' ')}
                </span>
              </div>
            </div>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)' }}>{c.body_sanitized}</p>
            {c.direction === 'inbound' && (
              <div className="actions" style={{ marginTop: '6px' }}>
                <select
                  aria-label={`Relink communication ${c.id}`}
                  value={c.application_id ?? ''}
                  onChange={(e) => {
                    const val = e.target.value ? Number(e.target.value) : null;
                    void action(async () => {
                      await api.relinkCommunication(c.id, val, false);
                      await onRefresh();
                      setMsg(val ? `Linked message #${c.id} to application #${val}.` : `Detached message #${c.id}.`);
                    });
                  }}
                >
                  <option value="">Unlinked</option>
                  {applications.map((a) => (
                    <option key={a.id} value={a.id}>
                      #{a.id} {a.job_title} ({a.employer_name})
                    </option>
                  ))}
                </select>
                {c.previous_application_id !== undefined && c.previous_application_id !== c.application_id && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      void action(async () => {
                        await api.relinkCommunication(c.id, null, true);
                        await onRefresh();
                        setMsg(`Restored previous link on message #${c.id}.`);
                      })
                    }
                  >
                    <Link2 size={13} /> Undo Link
                  </button>
                )}
                {c.application_id && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      void action(async () => {
                        const res = await api.draftReply(c.id);
                        await onRefresh();
                        setMsg(`Drafted approval-gated reply #${String(res.communication_id)} (never auto-sent).`);
                      })
                    }
                  >
                    Draft Approval Reply
                  </button>
                )}
              </div>
            )}
            {c.status === 'draft' &&
              c.approval_id &&
              applications
                .flatMap((a) => a.approvals)
                .filter((a) => a.id === c.approval_id)
                .map((a) => (
                  <div className="actions" key={a.id}>
                    {a.status === 'pending' ? (
                      [true, false].map((ok) => (
                        <button
                          className="btn"
                          key={String(ok)}
                          disabled={busy}
                          onClick={() =>
                            void action(async () => {
                              await api.decideApproval(a.id, ok);
                              await onRefresh();
                            })
                          }
                        >
                          {ok ? 'Approve dry run' : 'Reject'}
                        </button>
                      ))
                    ) : a.status === 'approved' ? (
                      <button
                        className="btn"
                        disabled={busy}
                        onClick={() =>
                          void action(async () => {
                            await api.sendOutreach(c.id, a.id, true);
                            await onRefresh();
                            setMsg('Rehearsal complete. Nothing sent.');
                          })
                        }
                      >
                        Rehearse outreach
                      </button>
                    ) : (
                      a.status
                    )}
                  </div>
                ))}
          </div>
        ))}
        {timelineFilter !== 'interviews' &&
          communications.length === 0 &&
          applications.every((a) => a.interviews.length === 0) && (
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>No interviews or messages logged yet.</p>
        )}
      </section>
    </div>
  );
};
