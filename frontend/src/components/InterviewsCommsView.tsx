import React, { useState } from 'react';
import { Calendar, Mail, Send } from 'lucide-react';
import { api } from '../api';
import type { ApplicationData, CommunicationData } from '../types';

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
  const [preview, setPreview] = useState<Array<Record<string, string>> | null>(null);
  const [busy, setBusy] = useState(false);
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

      <details className="card">
        <summary>Read-only Gmail & calendar previews</summary>
        <p>
          Requires separate short-lived Google access tokens in server settings. Preview the latest
          headers or events without importing them.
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
            <Calendar size={16} style={{ verticalAlign: 'middle' }} /> Schedule Interview & Prep Brief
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
              <button type="submit" className="btn btn-primary">
                Generate Interview Brief
              </button>
            </form>
          )}
        </section>

        <section className="card">
          <h2 className="card-title" style={{ marginBottom: '10px' }}>
            <Mail size={16} style={{ verticalAlign: 'middle' }} /> Log Inbound Email / Portal Reply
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
              <label htmlFor="in-body">Message Text (Sanitized Against Prompt Injection)</label>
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
          <Send size={15} style={{ verticalAlign: 'middle' }} /> Draft Approval-Gated Targeted Outreach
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
        <h3 className="card-title" style={{ marginBottom: '10px' }}>
          Scheduled Interviews & Communications
        </h3>
        {applications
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
              <strong>{iv.round_name}</strong> ({iv.mode}) ·{' '}
              {iv.scheduled_at ? new Date(iv.scheduled_at).toLocaleString() : 'Practice only'}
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
            </div>
          ))}
        {communications.map((c) => (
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
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px' }}>
              <span>
                <strong>
                  [{c.direction}] {c.subject}
                </strong>{' '}
                — {c.counterparty}
              </span>
              <span className="badge badge-neutral">{c.status}</span>
            </div>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)' }}>{c.body_sanitized}</p>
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
        {communications.length === 0 && applications.every((a) => a.interviews.length === 0) && (
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>No interviews or messages logged yet.</p>
        )}
      </section>
    </div>
  );
};
