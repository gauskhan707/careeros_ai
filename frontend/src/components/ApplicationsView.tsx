import React, { useState } from 'react';
import {
  CheckCircle2,
  Download,
  ExternalLink,
  FileText,
  Lock,
  PlayCircle,
  XCircle,
} from 'lucide-react';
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
              Prepare truthful DOCX/PDF materials, inspect diffs, resolve sensitive unknowns, and enforce cryptographic approvals (Dry-Run default ON).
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
                onClick={() => setSelectedId(app.id)}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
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
                    <strong>{app.job_title}</strong> · {app.employer_name}
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation();
                      void runAction(async () => {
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
              {selected.unknown_questions.length > 0 && (
                <div style={{ padding: '12px', background: 'var(--warn-soft)', borderRadius: '10px', marginBottom: '12px' }}>
                  <strong style={{ fontSize: '0.88rem', color: 'var(--warn)' }}>
                    Unknown Sensitive Questions (User Input Required)
                  </strong>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '8px' }}>
                    {selected.unknown_questions.map((uq) => (
                      <div key={uq.question_key} className="field">
                        <label htmlFor={`ans-${uq.question_key}`}>{uq.prompt}</label>
                        <input
                          id={`ans-${uq.question_key}`}
                          value={answerEdits[uq.question_key] ?? ''}
                          onChange={(e) =>
                            setAnswerEdits((prev) => ({ ...prev, [uq.question_key]: e.target.value }))
                          }
                          placeholder="Enter confirmed truthful answer..."
                        />
                      </div>
                    ))}
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={() =>
                        void runAction(async () => {
                          await api.saveAnswers(selected.id, answerEdits);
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
                <strong style={{ fontSize: '0.88rem' }}>Prepared Artifacts & ATS Checks ({selected.artifacts.length}):</strong>
                {selected.artifacts.length === 0 ? (
                  <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                    Click "Prepare Package" to synthesize truthful DOCX/PDF artifacts and master diff.
                  </p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '6px' }}>
                    {selected.artifacts.map((art) => (
                      <div
                        key={art.id}
                        style={{
                          border: '1px solid var(--border)',
                          borderRadius: '8px',
                          padding: '8px 10px',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: '8px',
                        }}
                      >
                        <div style={{ fontSize: '0.82rem' }}>
                          <strong>{art.artifact_type}</strong>
                          <div style={{ color: 'var(--text-muted)' }}>
                            ATS Readable: {art.ats_readability_report?.ats_readable ? 'Yes' : 'Check'} · Words:{' '}
                            {String(art.ats_readability_report?.extracted_words ?? 0)}
                          </div>
                        </div>
                        <a
                          href={`/api/applications/${selected.id}/artifacts/${art.id}/download`}
                          className="btn"
                        >
                          <Download size={14} /> Download
                        </a>
                      </div>
                    ))}
                    {selected.artifacts[0]?.diff_from_master?.[0]?.unified_diff_preview && (
                      <details>
                        <summary style={{ cursor: 'pointer', fontSize: '0.84rem', fontWeight: 600 }}>
                          Preview Unified Diff vs Master Résumé
                        </summary>
                        <pre
                          style={{
                            fontSize: '0.74rem',
                            background: 'var(--surface-muted)',
                            padding: '10px',
                            borderRadius: '8px',
                            overflowX: 'auto',
                            maxHeight: '180px',
                          }}
                        >
                          {selected.artifacts[0].diff_from_master[0].unified_diff_preview}
                        </pre>
                      </details>
                    )}
                  </div>
                )}
              </div>

              {/* Cryptographic Approval Gate */}
              <div style={{ padding: '12px', background: 'var(--surface-muted)', borderRadius: '10px', marginBottom: '12px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 700, fontSize: '0.9rem' }}>
                  <Lock size={15} /> Cryptographic Approval & Submission Gate
                </div>
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '10px' }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || selected.artifacts.length === 0}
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
                    disabled={busy}
                    onClick={() =>
                      void runAction(async () => {
                        await api.submitApplication(selected.id, 'manual_package', undefined, 'Submitted via official portal');
                      }, 'Recorded manual package submission.')
                    }
                  >
                    Mark Submitted Manually
                  </button>
                </div>

                {selected.approvals.length > 0 && (
                  <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                    {selected.approvals.slice(0, 3).map((ap) => (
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
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '6px' }}>
                          <span>
                            <strong>Approval #{ap.id}</strong> ({ap.status}) · {ap.dry_run ? 'Dry-Run' : 'Live'}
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
                        <div style={{ color: 'var(--text-muted)', marginTop: '3px', wordBreak: 'break-all' }}>
                          Hash: {ap.payload_hash.slice(0, 24)}...
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {Object.keys(selected.receipt || {}).length > 0 && (
                  <pre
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
