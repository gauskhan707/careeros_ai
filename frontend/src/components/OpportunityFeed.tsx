import React, { useState } from 'react';
import { ExternalLink, MapPin, ShieldAlert } from 'lucide-react';
import type { JobItem } from '../types';

interface Props {
  jobs: JobItem[];
  loading: boolean;
  includeDemo: boolean;
  onToggleDemo: (next: boolean) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onRefresh: () => Promise<void>;
}

const GEO_TIER_LABELS: Record<number, string> = {
  1: 'Tier 1 · Remote India',
  2: 'Tier 2 · Intl Remote (India Eligible)',
  3: 'Tier 3 · Mumbai / Navi Mumbai / Thane',
  4: 'Tier 4 · Pune',
  5: 'Tier 5 · Hyderabad',
  6: 'Tier 6 · Bangalore / Bengaluru',
  7: 'Tier 7 · Delhi NCR',
  8: 'Tier 8 · Other Indian Cities',
  9: 'Tier 9 · Intl Relocation / Visa',
};

export const OpportunityFeed: React.FC<Props> = ({
  jobs,
  loading,
  includeDemo,
  onToggleDemo,
  searchQuery,
  onSearchChange,
  onRefresh,
}) => {
  const [selectedJob, setSelectedJob] = useState<JobItem | null>(null);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Opportunity Feed (India-First 9-Tier Priority Order)</h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              Demo fixtures are clearly labeled and never mixed silently with live vacancies.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
            <input
              type="search"
              aria-label="Filter jobs"
              placeholder="Search title, employer, city..."
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              style={{ padding: '8px 11px', border: '1px solid var(--border)', borderRadius: '8px', minWidth: '220px' }}
            />
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '0.88rem' }}>
              <input
                type="checkbox"
                checked={includeDemo}
                onChange={(e) => onToggleDemo(e.target.checked)}
              />
              Show Demo Fixtures
            </label>
            <button type="button" className="btn btn-primary" onClick={onRefresh} disabled={loading}>
              Refresh
            </button>
          </div>
        </div>
      </section>

      {loading ? (
        <div className="card" role="status">Loading opportunities...</div>
      ) : jobs.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>
            No opportunities match your current filters. Load the 6-month sample fixture in Profile or run Live Discovery in Phase 2+.
          </p>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: selectedJob ? '1fr 420px' : '1fr', gap: '16px' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {jobs.map((job) => (
              <article
                key={job.id}
                className="card"
                style={{ cursor: 'pointer', borderColor: selectedJob?.id === job.id ? 'var(--primary)' : undefined }}
                onClick={() => setSelectedJob(job)}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
                  <div>
                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap', marginBottom: '6px' }}>
                      <span className={`badge ${job.is_demo ? 'badge-demo' : 'badge-live'}`}>
                        {job.is_demo ? 'DEMO FIXTURE' : 'LIVE SOURCE'}
                      </span>
                      <span className="badge badge-neutral">
                        {GEO_TIER_LABELS[job.geo_tier] || `Tier ${job.geo_tier}`}
                      </span>
                      <span className="badge badge-neutral" style={{ textTransform: 'capitalize' }}>
                        {job.work_mode}
                      </span>
                      {job.eligibility && (
                        <span
                          className={`badge ${
                            job.eligibility.status === 'eligible'
                              ? 'badge-live'
                              : job.eligibility.status === 'ineligible'
                                ? 'badge-danger'
                                : 'badge-warn'
                          }`}
                        >
                          {job.eligibility.status.replace('_', ' ')}
                        </span>
                      )}
                    </div>
                    <h3 style={{ margin: '0 0 2px', fontSize: '1.05rem' }}>{job.canonical_title}</h3>
                    <div style={{ fontSize: '0.9rem', color: 'var(--text-muted)', display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
                      <span>{job.employer_name}</span>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        <MapPin size={14} /> {job.location_raw || 'Unknown location'}
                      </span>
                    </div>
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    {job.match ? (
                      <div>
                        <div style={{ fontSize: '1.35rem', fontWeight: 700, color: 'var(--primary)' }}>
                          {Math.round(job.match.overall_score)}%
                        </div>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Heuristic Fit</div>
                      </div>
                    ) : (
                      <span className="badge badge-neutral">Unscored</span>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>

          {selectedJob && (
            <aside className="card" aria-label="Selected job details">
              <div className="card-header">
                <h3 className="card-title">{selectedJob.canonical_title}</h3>
                <button type="button" className="btn" onClick={() => setSelectedJob(null)}>
                  Close
                </button>
              </div>
              <p style={{ marginTop: 0, color: 'var(--text-muted)' }}>
                {selectedJob.employer_name} · {selectedJob.location_raw}
              </p>
              {selectedJob.injection_flags.length > 0 && (
                <div className="banner banner-error" style={{ marginBottom: '12px' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                    <ShieldAlert size={16} /> Untrusted prompt directives neutralized
                  </span>
                </div>
              )}
              <p style={{ fontSize: '0.9rem', whiteSpace: 'pre-wrap' }}>{selectedJob.description_sanitized}</p>
              <div style={{ marginTop: '12px' }}>
                <strong>Required Skills:</strong>{' '}
                {selectedJob.required_skills.length ? selectedJob.required_skills.join(', ') : 'Not explicitly listed'}
              </div>
              <div style={{ marginTop: '12px' }}>
                <strong>Sources & Attribution:</strong>
                <ul style={{ paddingLeft: '18px', margin: '6px 0' }}>
                  {selectedJob.sources.map((s, i) => (
                    <li key={i} style={{ fontSize: '0.86rem' }}>
                      {s.source_name} —{' '}
                      <a href={s.apply_url} target="_blank" rel="noreferrer">
                        Original Link <ExternalLink size={12} />
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            </aside>
          )}
        </div>
      )}
    </div>
  );
};
