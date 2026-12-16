import React, { useState } from 'react';
import { CheckCircle2, Download, ExternalLink, FileText, Lock, PlayCircle, XCircle } from 'lucide-react';
import { api } from '../api';
import type { ApplicationData } from '../types';

interface Props {
  applications: ApplicationData[];
  onRefresh: () => Promise<void>;
}

export const ApplicationsView: React.FC<Props> = ({ applications, onRefresh }) => {
  const [selectedId, setSelectedId] = useState<number | null>(applications[0]?.id ?? null);
  const [answerEdits, setAnswerEdits] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const selected = applications.find((a) => a.id === selectedId) || applications[0] || null;

  const [reuse, setReuse] = useState(false);
  const show = (id: number) => {
    if (id !== selectedId) {
      setAnswerEdits({});
      setReuse(false);
      setSelectedId(id);
      setMsg('');
    }
  };
  const diff = selected?.artifacts.find((a) => a.artifact_type === 'tailored_resume_docx')
    ?.diff_from_master?.[0]?.unified_diff_preview;
  const approvals = selected?.approvals.filter((a) => a.action_type === 'submit_application') ?? [];
  const transitions: Record<string, string[]> = {
    submitted: ['awaiting', 'interview', 'offer', 'rejected', 'withdrawn'],
    awaiting: ['interview', 'offer', 'rejected', 'withdrawn'],
    interview: ['offer', 'rejected', 'withdrawn'],
    offer: ['withdrawn'],
  };
  const runAction = async (fn: () => Promise<void>, successText: string) => {
    setBusy(true);
    setError('');
    setMsg('');
    try {
      await fn();
      await onRefresh();
      setMsg(successText);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
        </div>
      )}
      {msg && (
        <div className="banner banner-info" role="status">
          <span>{msg}</span>
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Applications & Approval Queue ({applications.length})</h2>
            <p style={{ margin: '3px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              Prepare truthful DOCX/PDF materials, inspect diffs, resolve sensitive unknowns, and enforce
              cryptographic approvals (Dry-Run default ON).
            </p>
          </div>
        </div>
      </section>

      {applications.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>
            No applications shortlisted yet. Open Opportunity Feed and click Shortlist on any role.
          </p>
        </div>
      ) : (
        <div className="feed-layout with-detail">
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {applications.map((app) => (
              <article
                key={app.id}
                className="card"
                style={{
                  cursor: 'pointer',
                  borderColor: selected?.id === app.id ? 'var(--primary)' : undefined,
                }}
                onClick={() => show(app.id)}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    gap: '10px',
                    flexWrap: 'wrap',
                  }}
                >
                  <div>
                    <div style={{ display: 'flex', gap: '6px', marginBottom: '5px', flexWrap: 'wrap' }}>
                      <span className={`badge ${app.is_demo ? 'badge-demo' : 'badge-live'}`}>
                        {app.is_demo ? 'DEMO' : 'LIVE'}
                      </span>
                      <span className="badge badge-neutral" style={{ textTransform: 'uppercase' }}>
                        {app.status}
                      </span>
                      <span className="badge badge-neutral">{app.submission_mode}</span>
                    </div>
                    <button className="title-btn" onClick={() => show(app.id)}>
                      {app.job_title}
                    </button>{' '}
                    · {app.employer_name}
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !['shortlisted', 'prepared', 'approved'].includes(app.status)}
                    onClick={(e) => {
                      e.stopPropagation();
                      void runAction(async () => {
                        show(app.id);
                        await api.prepareApplication(app.id);
                      }, `Prepared tailored DOCX/PDF package for ${app.job_title}.`);
                    }}
                  >
                    <FileText size={14} /> Prepare Package
                  </button>
                </div>
              </article>
            ))}
          </div>

          {selected && (
            <aside className="card" aria-label="Application approval and artifacts">
              <div className="card-header">
                <h3 className="card-title">{selected.job_title}</h3>
                <a href={selected.official_apply_url} target="_blank" rel="noreferrer" className="btn">
                  Apply URL <ExternalLink size={14} />
                </a>
              </div>

              {/* Unknown Sensitive Screening Questions */}
              <p>
                {selected.employer_name} · {selected.status}
              </p>
              <div className="actions">
                {(transitions[selected.status] ?? []).map((status) => (
                  <button
                    className="btn"
                    key={status}
                    disabled={busy}
                    onClick={() =>
                      void runAction(async () => {
                        await api.updateApplicationStatus(selected.id, status);
                      }, 'Updated tracking status')
                    }
                  >
                    Mark {status}
                  </button>
                ))}
              </div>
              {selected.status === 'failed_uncertain' && (
                <button
                  className="btn"
                  onClick={() => {
                    const note = window.prompt('Confirm no submission was made and record the evidence');
                    if (note?.trim())
                      void runAction(async () => {
                        await api.updateApplicationStatus(selected.id, 'prepared', note);
                      }, 'Ready for review');
                  }}
                >
                  Resolve uncertain submission
                </button>
              )}
              {(selected.unknown_questions.length > 0 ||
                Object.keys(selected.screening_answers).length > 0) && (
                <div
                  style={{
                    padding: '12px',
                    background: 'var(--warn-soft)',
                    borderRadius: '10px',
                    marginBottom: '12px',
                  }}
                >
                  <strong style={{ fontSize: '0.88rem', color: 'var(--warn)' }}>
                    {selected.unknown_questions.length
                      ? 'Please confirm your answers'
                      : 'Saved screening answers'}
                  </strong>
                  <div
                    style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '8px' }}
                  >
                    {[
                      ...selected.unknown_questions,
                      ...Object.keys(selected.screening_answers)
                        .filter((k) => !selected.unknown_questions.some((q) => q.question_key === k))
                        .map((k) => ({ question_key: k, prompt: k.replaceAll('_', ' ') })),
                    ].map((uq) => (
                      <div key={uq.question_key} className="field">
                        <label htmlFor={`ans-${uq.question_key}`}>{uq.prompt}</label>
                        <input
                          id={`ans-${uq.question_key}`}
                          value={
                            answerEdits[uq.question_key] ??
                            selected.screening_answers[uq.question_key] ??
                            ''
                          }
                          onChange={(e) =>
                            setAnswerEdits((prev) => ({ ...prev, [uq.question_key]: e.target.value }))
                          }
                          placeholder="Enter confirmed truthful answer..."
                        />
                      </div>
                    ))}
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={reuse}
                        onChange={(e) => setReuse(e.target.checked)}
                      />
                      Reuse these edits in future applications
                    </label>
                    <button
                      className="btn btn-primary"
                      disabled={busy || !Object.keys(answerEdits).length || !!selected.submitted_at}
                      onClick={() =>
                        void runAction(async () => {
                          await api.saveAnswers(selected.id, answerEdits, reuse);
                          setAnswerEdits({});
                          setReuse(false);
                        }, 'Saved verified screening answers (any prior stale approvals invalidated).')
                      }
                    >
                      Save Answers
                    </button>
                  </div>
                </div>
              )}

              {/* Generated Artifacts + Diff + ATS Verification */}
              <div style={{ marginBottom: '14px' }}>
                <strong style={{ fontSize: '0.88rem' }}>
                  Prepared Artifacts & ATS Checks ({selected.artifacts.length}):
                </strong>
                {selected.artifacts.length === 0 ? (
                  <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                    Prepare your package to review the documents and compare them with your résumé.
                  </p>
                ) : (
                  <div
                    style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '6px' }}
                  >
                    {selected.artifacts.map((art, index) => (
                      <div
                        key={art.id}
                        style={{
                          border: '1px solid var(--border)',
                          borderRadius: '8px',
                          padding: '8px 10px',
                          flexWrap: 'wrap',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: '8px',
                        }}
                      >
                        <div style={{ fontSize: '0.82rem' }}>
                          <strong>{art.artifact_type}</strong>
                          <div>
                            {index < 3 ? 'Current package' : 'Previous revision'} · #{art.id}
                          </div>
                          <div style={{ color: 'var(--text-muted)' }}>
                            ATS Readable: {art.ats_readability_report?.ats_readable ? 'Yes' : 'Check'} ·
                            Words: {String(art.ats_readability_report?.extracted_words ?? 0)}
                          </div>
                        </div>
                        <button
                          className="btn"
                          onClick={() =>
                            api
                              .download(selected.id, art.id, art.artifact_type)
                              .catch((e) => setError(String(e)))
                          }
                        >
                          <Download size={14} /> Download
                        </button>
                        <details style={{ width: '100%' }}>
                          <summary>Review text & evidence</summary>
                          <pre tabIndex={0}>{art.content_text}</pre>
                          <a
                            className="btn"
                            download={art.artifact_type + '.txt'}
                            href={
                              'data:text/plain;charset=utf-8,' + encodeURIComponent(art.content_text)
                            }
                          >
                            Save text
                          </a>
                          <pre tabIndex={0}>{JSON.stringify(art.source_facts, null, 2)}</pre>
                          <small>SHA-256 {art.sha256}</small>
                        </details>
                      </div>
                    ))}
                    {diff && (
                      <details>
                        <summary style={{ cursor: 'pointer', fontSize: '0.84rem', fontWeight: 600 }}>
                          Preview Unified Diff vs Master Résumé
                        </summary>
                        <pre
                          tabIndex={0}
                          style={{
                            fontSize: '0.74rem',
                            background: 'var(--surface-muted)',
                            padding: '10px',
                            borderRadius: '8px',
                            overflowX: 'auto',
                            maxHeight: '180px',
                          }}
                        >
                          {diff}
                        </pre>
                      </details>
                    )}
                  </div>
                )}
              </div>

              {/* Cryptographic Approval Gate */}
              <div
                style={{
                  padding: '12px',
                  background: 'var(--surface-muted)',
                  borderRadius: '10px',
                  marginBottom: '12px',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    fontWeight: 700,
                    fontSize: '0.9rem',
                  }}
                >
                  <Lock size={15} /> Cryptographic Approval & Submission Gate
                </div>
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '10px' }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={
                      busy ||
                      selected.artifacts.length === 0 ||
                      !!selected.unknown_questions.length ||
                      !!selected.submitted_at ||
                      Object.keys(answerEdits).length > 0
                    }
                    onClick={() =>
                      void runAction(async () => {
                        await api.requestApproval(selected.id, true);
                      }, 'Created SHA-256 bound Dry-Run approval request.')
                    }
                  >
                    Request Dry-Run Approval
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || !['prepared', 'approved'].includes(selected.status)}
                    onClick={() => {
                      const note = window.prompt(
                        'Only record a submission you already made yourself. Enter a receipt or confirmation note.',
                      );
                      if (note?.trim())
                        void runAction(async () => {
                          await api.submitApplication(selected.id, 'manual_package', undefined, note);
                        }, 'Recorded manual package submission.');
                    }}
                  >
                    Mark Submitted Manually
                  </button>
                </div>

                {approvals.length > 0 && (
                  <div
                    style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '6px' }}
                  >
                    {approvals.slice(0, 3).map((ap) => (
                      <div
                        key={ap.id}
                        style={{
                          background: '#fff',
                          border: '1px solid var(--border)',
                          borderRadius: '8px',
                          padding: '8px 10px',
                          fontSize: '0.8rem',
                        }}
                      >
                        <div
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: '6px',
                          }}
                        >
                          <span>
                            <strong>Approval #{ap.id}</strong> ({ap.status}) ·{' '}
                            {ap.dry_run ? 'Dry-Run' : 'Live'}
                          </span>
                          {ap.status === 'pending' && (
                            <div style={{ display: 'flex', gap: '6px' }}>
                              <button
                                type="button"
                                className="btn btn-success"
                                onClick={() =>
                                  void runAction(async () => {
                                    await api.decideApproval(ap.id, true);
                                  }, `Approved #${ap.id}.`)
                                }
                              >
                                <CheckCircle2 size={13} /> Approve
                              </button>
                              <button
                                type="button"
                                className="btn btn-danger"
                                onClick={() =>
                                  void runAction(async () => {
                                    await api.decideApproval(ap.id, false);
                                  }, `Rejected #${ap.id}.`)
                                }
                              >
                                <XCircle size={13} /> Reject
                              </button>
                            </div>
                          )}
                          {ap.status === 'approved' && (
                            <button
                              type="button"
                              className="btn btn-primary"
                              onClick={() =>
                                void runAction(async () => {
                                  await api.submitApplication(selected.id, 'dry_run', ap.id);
                                }, 'Executed Dry-Run submission with zero external side effects.')
                              }
                            >
                              <PlayCircle size={13} /> Execute Dry-Run
                            </button>
                          )}
                        </div>
                        <div
                          style={{
                            color: 'var(--text-muted)',
                            marginTop: '3px',
                            wordBreak: 'break-all',
                          }}
                        >
                          {ap.target_destination} · Expires {new Date(ap.expires_at).toLocaleString()} ·
                          SHA-256 {ap.payload_hash}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {Object.keys(selected.receipt || {}).length > 0 && (
                  <pre
                    tabIndex={0}
                    style={{
                      marginTop: '10px',
                      fontSize: '0.75rem',
                      background: '#fff',
                      padding: '8px',
                      borderRadius: '8px',
                      overflowX: 'auto',
                    }}
                  >
                    {JSON.stringify(selected.receipt, null, 2)}
                  </pre>
                )}
              </div>
            </aside>
          )}
        </div>
      )}
    </div>
  );
};
