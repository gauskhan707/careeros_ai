import React, { useRef, useState } from 'react';
import {
  ArrowLeft,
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
import { safeHref } from '../utils/safeHref';
import { ConfirmDialog } from './ConfirmDialog';

const APP_STATUS_LABELS: Record<string, string> = {
  shortlisted: 'Saved',
  prepared: 'Docs Ready',
  awaiting_review: 'Needs Review',
  approved: 'Approved (Practice)',
  submitted: 'Applied',
  awaiting: 'Waiting Reply',
  awaiting_response: 'Waiting Reply',
  interview: 'Interviewing',
  offer: 'Offer',
  rejected: 'Not Selected',
  withdrawn: 'Withdrawn',
  failed_uncertain: 'Check Status',
};

const ARTIFACT_LABELS: Record<string, string> = {
  tailored_resume_docx: 'Tailored Resume (Word .docx)',
  tailored_resume_pdf: 'Tailored Resume (PDF)',
  cover_letter_pdf: 'Cover Letter (PDF)',
};

const formatAppStatus = (status: string) =>
  APP_STATUS_LABELS[status] ?? status.replaceAll('_', ' ');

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
  const listRef = useRef<HTMLDivElement>(null);
  const detailRef = useRef<HTMLElement>(null);

  const selected = applications.find((a) => a.id === selectedId) || applications[0] || null;

  const [editingArtifactId, setEditingArtifactId] = useState<number | null>(null);
  const [artifactDraft, setArtifactDraft] = useState('');
  const [reuse, setReuse] = useState(false);
  const [promptDialog, setPromptDialog] = useState<{
    title: string;
    description: string;
    confirmLabel: string;
    inputLabel: string;
    inputPlaceholder: string;
    onConfirm: (note: string) => Promise<void>;
  } | null>(null);
  const show = (id: number) => {
    if (id !== selectedId) {
      setAnswerEdits({});
      setEditingArtifactId(null);
      setReuse(false);
      setSelectedId(id);
      setMsg('');
    }
    if (typeof window !== 'undefined' && window.innerWidth <= 1110) {
      requestAnimationFrame(() => {
        detailRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      });
    }
  };
  const diff = selected?.artifacts.find((a) => a.artifact_type === 'tailored_resume_docx')
    ?.diff_from_master?.[0]?.unified_diff_preview;
  const approvals = selected?.approvals.filter((a) => a.action_type === 'submit_application') ?? [];
  const transitions: Record<string, string[]> = {
    submitted: ['awaiting_response', 'interview', 'offer', 'rejected', 'withdrawn'],
    awaiting: ['interview', 'offer', 'rejected', 'withdrawn'],
    awaiting_response: ['interview', 'offer', 'rejected', 'withdrawn'],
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
            <h2 className="card-title">Saved Applications ({applications.length})</h2>
            <p style={{ margin: '3px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              Prepare your resume and cover letter, answer screening questions, run a safety check,
              then apply directly on the company&apos;s site (Practice Mode is ON by default).
            </p>
          </div>
        </div>
      </section>

      {applications.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>
            No applications saved yet. Open Jobs and tap Shortlist on any role to begin.
          </p>
        </div>
      ) : (
        <div className="feed-layout with-detail">
          <div ref={listRef} style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {applications.map((app) => (
              <article
                key={app.id}
                className="card job-card"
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
                    <div style={{ display: 'flex', gap: '6px', marginBottom: '6px', flexWrap: 'wrap' }}>
                      <span className={`badge ${app.is_demo ? 'badge-demo' : 'badge-live'}`}>
                        {app.is_demo ? 'Sample' : 'Live'}
                      </span>
                      <span className="badge badge-neutral">
                        {formatAppStatus(app.status)}
                      </span>
                      <span className="badge badge-neutral">
                        {app.submission_mode === 'manual_package'
                          ? 'Manual Apply'
                          : app.submission_mode === 'dry_run'
                            ? 'Practice Mode'
                            : app.submission_mode.replaceAll('_', ' ')}
                      </span>
                      {app.claims_verified === false ? (
                        <span className="badge badge-warn">Check Claims</span>
                      ) : (
                        app.artifacts.length > 0 && (
                          <span className="badge badge-live">Facts Checked</span>
                        )
                      )}
                    </div>
                    <button
                      type="button"
                      className="title-btn"
                      onClick={(e) => {
                        e.stopPropagation();
                        show(app.id);
                      }}
                    >
                      {app.job_title}
                    </button>{' '}
                    · {app.employer_name}
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={
                      busy || !['shortlisted', 'prepared', 'awaiting_review', 'approved'].includes(app.status)
                    }
                    onClick={(e) => {
                      e.stopPropagation();
                      void runAction(async () => {
                        show(app.id);
                        await api.prepareApplication(app.id);
                      }, `Prepared tailored resume & cover letter for ${app.job_title}.`);
                    }}
                  >
                    <FileText size={14} /> Prepare Package
                  </button>
                </div>
              </article>
            ))}
          </div>

          {selected && (
            <aside
              ref={detailRef}
              className="card detail"
              aria-label="Application approval and artifacts"
            >
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="btn mobile-only-btn"
                    onClick={() => listRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })}
                  >
                    <ArrowLeft size={14} /> Back to List
                  </button>
                  <h3 className="card-title">{selected.job_title}</h3>
                </div>
                {(() => {
                  const safeApplyUrl = safeHref(selected.official_apply_url);
                  return safeApplyUrl ? (
                    <a
                      href={safeApplyUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="btn"
                    >
                      Apply on Company Site <ExternalLink size={14} />
                    </a>
                  ) : (
                    <span className="badge badge-danger">Unsafe link blocked</span>
                  );
                })()}
              </div>

              <div className="progress-steps" aria-label="Application progress">
                <div
                  className={`progress-step ${
                    selected.artifacts.length > 0 ? 'done' : 'active'
                  }`}
                >
                  1. Prepare Docs
                </div>
                <div
                  className={`progress-step ${
                    selected.artifacts.length > 0 && selected.unknown_questions.length === 0
                      ? 'done'
                      : selected.artifacts.length > 0
                        ? 'active'
                        : ''
                  }`}
                >
                  2. Screening Questions
                </div>
                <div
                  className={`progress-step ${
                    approvals.some((a) => a.status === 'executed' || a.status === 'approved') ||
                    selected.submitted_at
                      ? 'done'
                      : selected.artifacts.length > 0 && selected.unknown_questions.length === 0
                        ? 'active'
                        : ''
                  }`}
                >
                  3. Practice Safety Check
                </div>
                <div
                  className={`progress-step ${
                    selected.submitted_at
                      ? 'done'
                      : approvals.some((a) => a.status === 'executed' || a.status === 'approved')
                        ? 'active'
                        : ''
                  }`}
                >
                  4. Apply &amp; Confirm
                </div>
              </div>

              {selected.verification_status && selected.verification_status !== 'verified' && (
                <div className="banner banner-warn" style={{ marginBottom: '10px' }}>
                  <span>
                    <strong>External Link Caution ({selected.verification_status}):</strong> Verify the
                    employer domain personally before entering sensitive credentials externally. Opening
                    Apply URL never marks this application as submitted.
                  </span>
                </div>
              )}

              {/* Unknown Sensitive Screening Questions */}
              <p>
                {selected.employer_name} · <strong>{formatAppStatus(selected.status)}</strong>
                {selected.manual_confirmation_source && selected.manual_confirmation_source !== 'none'
                  ? ` (${selected.manual_confirmation_source.replaceAll('_', ' ')})`
                  : ''}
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
                    Mark {formatAppStatus(status)}
                  </button>
                ))}
              </div>
              {(selected.status === 'failed_uncertain' || selected.status === 'needs_verification') && (
                <div
                  className="banner banner-warn"
                  style={{ marginBottom: '10px', flexDirection: 'column', alignItems: 'flex-start', gap: '8px' }}
                >
                  <strong>Submission Uncertain — Reconciliation Required:</strong>
                  <span style={{ fontSize: '0.84rem' }}>
                    Automatic retries are disabled. Verify on the employer portal whether submission completed.
                  </span>
                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => {
                        setPromptDialog({
                          title: 'Confirm External Submission',
                          description:
                            'Enter confirmation receipt or portal evidence showing you submitted this application.',
                          confirmLabel: 'Confirm Submitted',
                          inputLabel: 'Confirmation receipt or portal evidence',
                          inputPlaceholder:
                            'e.g., Portal confirmation ID #ABC-123 or confirmation email summary',
                          onConfirm: async (note) => {
                            await runAction(async () => {
                              await api.reconcileSubmission(selected.id, 'confirmed_submitted', note);
                            }, 'Reconciled as submitted with confirmation note.');
                          },
                        });
                      }}
                    >
                      Confirm Submitted (With Receipt)
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        setPromptDialog({
                          title: 'Resolve Uncertain Submission',
                          description:
                            'Confirm no submission was made and record the verification evidence.',
                          confirmLabel: 'Mark Not Submitted',
                          inputLabel: 'Verification evidence',
                          inputPlaceholder: 'e.g., Verified ATS portal still shows draft status',
                          onConfirm: async (note) => {
                            await runAction(async () => {
                              await api.reconcileSubmission(selected.id, 'confirmed_not_submitted', note);
                            }, 'Ready for review');
                          },
                        });
                      }}
                    >
                      Resolve uncertain submission
                    </button>
                  </div>
                </div>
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

              {/* Generated Documents + Diff */}
              <div style={{ marginBottom: '14px' }}>
                <strong style={{ fontSize: '0.9rem' }}>
                  Prepared Documents ({selected.artifacts.length}):
                </strong>
                {selected.artifacts.length === 0 ? (
                  <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                    Tap &ldquo;Prepare Package&rdquo; first to generate your tailored resume and cover letter.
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
                          padding: '10px 12px',
                          flexWrap: 'wrap',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: '8px',
                        }}
                      >
                        <div style={{ fontSize: '0.84rem' }}>
                          <strong>{ARTIFACT_LABELS[art.artifact_type] ?? art.artifact_type}</strong>
                          <div>
                            {index < 3 ? 'Latest version' : 'Older draft'} · #{art.id}
                          </div>
                          <div style={{ color: 'var(--text-muted)' }}>
                            Easy for job portals to read: {art.ats_readability_report?.ats_readable ? 'Yes' : 'Needs check'} ·{' '}
                            {String(art.ats_readability_report?.extracted_words ?? 0)} words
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
                          <summary>Review &amp; edit text safely</summary>
                          {editingArtifactId === art.id ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '6px' }}>
                              <textarea
                                rows={8}
                                aria-label={`Edit ${art.artifact_type}`}
                                value={artifactDraft}
                                onChange={(e) => setArtifactDraft(e.target.value)}
                              />
                              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                                <button
                                  type="button"
                                  className="btn btn-primary"
                                  disabled={busy}
                                  onClick={() =>
                                    void runAction(async () => {
                                      await api.editArtifact(selected.id, art.id, artifactDraft);
                                      setEditingArtifactId(null);
                                    }, 'Saved verified edit and checked readability.')
                                  }
                                >
                                  Save Verified Edit
                                </button>
                                <button
                                  type="button"
                                  className="btn"
                                  onClick={() => setEditingArtifactId(null)}
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          ) : (
                            <pre tabIndex={0}>{art.content_text}</pre>
                          )}
                          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '6px' }}>
                            <button
                              type="button"
                              className="btn"
                              onClick={() =>
                                api
                                  .download(selected.id, art.id, art.artifact_type, 'txt')
                                  .catch((e) => setError(String(e)))
                              }
                            >
                              Save Text (.txt)
                            </button>
                            {!selected.submitted_at && (
                              <button
                                type="button"
                                className="btn"
                                onClick={() => {
                                  setEditingArtifactId(art.id);
                                  setArtifactDraft(art.content_text);
                                }}
                              >
                                Edit &amp; Re-verify
                              </button>
                            )}
                          </div>
                          <details style={{ marginTop: 8 }}>
                            <summary style={{ fontSize: '0.8rem' }}>Source facts &amp; file hash</summary>
                            <pre tabIndex={0}>{JSON.stringify(art.source_facts, null, 2)}</pre>
                            <small>SHA-256: {art.sha256}</small>
                          </details>
                        </details>
                      </div>
                    ))}
                    {diff && (
                      <details>
                        <summary style={{ cursor: 'pointer', fontSize: '0.84rem', fontWeight: 600 }}>
                          Compare Changes vs Your Master Resume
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

              {/* Review & Apply Checklist */}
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
                    fontSize: '0.92rem',
                  }}
                >
                  <Lock size={15} /> Review &amp; Safe Submission Checklist
                </div>
                <p style={{ margin: '4px 0 0', fontSize: '0.81rem', color: 'var(--text-muted)' }}>
                  Practice mode prevents automatic sending. Run a practice check first or record your manual submission.
                </p>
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
                      }, 'Created practice safety check request ready for your approval.')
                    }
                  >
                    Request Practice Check
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || !['prepared', 'approved'].includes(selected.status)}
                    onClick={() => {
                      setPromptDialog({
                        title: 'Mark Submitted Manually',
                        description:
                          'Only record a submission you already completed yourself on the employer website.',
                        confirmLabel: 'Record Submission',
                        inputLabel: 'Receipt or confirmation note',
                        inputPlaceholder: 'e.g., Submitted via employer website at 14:30 IST',
                        onConfirm: async (note) => {
                          await runAction(async () => {
                            await api.submitApplication(selected.id, 'manual_package', undefined, note);
                          }, 'Recorded manual submission.');
                        },
                      });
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
                          padding: '10px',
                          fontSize: '0.82rem',
                        }}
                      >
                        <div
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: '6px',
                            flexWrap: 'wrap',
                          }}
                        >
                          <span>
                            <strong>Check #{ap.id}</strong> ({ap.status}) ·{' '}
                            {ap.dry_run ? 'Practice Only' : 'Live'}
                          </span>
                          {ap.status === 'pending' && (
                            <div style={{ display: 'flex', gap: '6px' }}>
                              <button
                                type="button"
                                className="btn btn-success"
                                onClick={() =>
                                  void runAction(async () => {
                                    await api.decideApproval(ap.id, true);
                                  }, `Approved practice check #${ap.id}.`)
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
                                  }, `Rejected check #${ap.id}.`)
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
                                }, 'Practice check finished safely with nothing sent outside.')
                              }
                            >
                              <PlayCircle size={13} /> Run Practice Check
                            </button>
                          )}
                        </div>
                        <details style={{ marginTop: 4 }}>
                          <summary style={{ fontSize: '0.78rem' }}>Verification details &amp; expiry</summary>
                          <div style={{ color: 'var(--text-muted)', marginTop: '3px', wordBreak: 'break-all' }}>
                            Target: {ap.target_destination} · Expires {new Date(ap.expires_at).toLocaleString()} ·
                            SHA-256: {ap.payload_hash}
                          </div>
                        </details>
                      </div>
                    ))}
                  </div>
                )}

                <div
                  style={{
                    marginTop: '10px',
                    padding: '10px 12px',
                    background: '#fff',
                    borderRadius: '8px',
                    border: '1px solid var(--border)',
                    fontSize: '0.82rem',
                  }}
                >
                  <strong>How to Apply Yourself</strong>
                  <ol style={{ margin: '6px 0 0 18px', padding: 0 }}>
                    <li>Download your tailored resume and cover letter above.</li>
                    <li>
                      Open <strong>Apply on Company Site</strong> (merely viewing the link never marks it applied).
                    </li>
                    <li>Fill in the company form using your saved answers, then tap <strong>Mark Submitted Manually</strong>.</li>
                  </ol>
                </div>
                {((selected.submission_attempts || []).length > 0 || Object.keys(selected.receipt || {}).length > 0) && (
                  <details style={{ marginTop: '10px', fontSize: '0.8rem' }}>
                    <summary>Technical Check History &amp; Receipt</summary>
                    {(selected.submission_attempts || []).length > 0 && (
                      <div style={{ marginTop: '6px', color: 'var(--text-muted)' }}>
                        <strong>Submission attempts:</strong>{' '}
                        {(selected.submission_attempts || [])
                          .slice(0, 3)
                          .map((sa) => `#${sa.id} (${sa.connector_key}: ${sa.attempt_status})`)
                          .join(' · ')}
                      </div>
                    )}
                    {Object.keys(selected.receipt || {}).length > 0 && (
                      <pre
                        tabIndex={0}
                        style={{
                          marginTop: '8px',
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
                  </details>
                )}
              </div>
            </aside>
          )}
        </div>
      )}
      <ConfirmDialog
        open={Boolean(promptDialog)}
        title={promptDialog?.title ?? ''}
        description={promptDialog?.description ?? ''}
        confirmLabel={promptDialog?.confirmLabel ?? 'Confirm'}
        inputLabel={promptDialog?.inputLabel}
        inputPlaceholder={promptDialog?.inputPlaceholder}
        requireInput
        onCancel={() => setPromptDialog(null)}
        onConfirm={async (note) => {
          const action = promptDialog?.onConfirm;
          setPromptDialog(null);
          if (action) await action(note);
        }}
      />
    </div>
  );
};
