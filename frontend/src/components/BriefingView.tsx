import React from 'react';
import { AlertTriangle, CheckCircle2, Compass, Play, Sparkles } from 'lucide-react';
import type { ApplicationData, DailyBriefingData, JobItem, ProfileData, SystemStatus } from '../types';

interface Props {
  status: SystemStatus | null;
  profile: ProfileData | null;
  jobs: JobItem[];
  applications: ApplicationData[];
  briefings: DailyBriefingData[];
  onNavigate: (tab: 'feed' | 'applications' | 'discovery' | 'profile') => void;
  onRunMatching: () => Promise<void>;
  onSeedDemo: () => Promise<void>;
}

export const BriefingView: React.FC<Props> = ({
  status,
  profile,
  jobs,
  applications,
  briefings,
  onNavigate,
  onRunMatching,
  onSeedDemo,
}) => {
  const eligible = jobs.filter((j) => j.eligibility?.status === 'eligible');
  const stretch = jobs.filter((j) => j.eligibility?.is_stretch_role);
  const pendingApprovals = applications.filter((a) =>
    a.approvals.some((ap) => ap.status === 'pending' || ap.status === 'approved'),
  );
  const latestBriefing = briefings[0] || null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Daily Career Briefing ({status?.timezone || 'Asia/Kolkata'})</h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
              Verified snapshot of your opportunities, eligibility matches, and pending approvals. Zero fabricated metrics.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary" onClick={() => void onRunMatching()}>
              <Play size={15} /> Re-Evaluate Matches
            </button>
            <button type="button" className="btn" onClick={() => onNavigate('feed')}>
              <Compass size={15} /> Open Priority Feed
            </button>
            {jobs.length === 0 && (
              <button type="button" className="btn" onClick={() => void onSeedDemo()}>
                <Sparkles size={15} /> Load 6M Sample Scenario
              </button>
            )}
          </div>
        </div>

        {latestBriefing && (
          <div className="banner banner-info" style={{ marginTop: '10px' }}>
            <div>
              <strong>Briefing ({latestBriefing.briefing_date}):</strong> {latestBriefing.summary_text}
              {latestBriefing.partial_warnings.length > 0 && (
                <div style={{ marginTop: '4px', color: 'var(--warn)', fontSize: '0.84rem' }}>
                  <AlertTriangle size={14} style={{ verticalAlign: 'middle' }} /> Partial warnings:{' '}
                  {latestBriefing.partial_warnings.join('; ')}
                </div>
              )}
            </div>
          </div>
        )}
      </section>

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Eligible Matches</div>
          <div className="kpi-value" style={{ color: 'var(--success)' }}>{eligible.length}</div>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>Verified mandatory constraints</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Stretch Opportunities</div>
          <div className="kpi-value" style={{ color: 'var(--warn)' }}>{stretch.length}</div>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>Flexible experience band</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Active Applications</div>
          <div className="kpi-value">{applications.length}</div>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
            {pendingApprovals.length} awaiting approval/action
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Stored Jobs (Live / Demo)</div>
          <div className="kpi-value">
            {status?.counts?.jobs_live ?? 0} / {status?.counts?.jobs_demo ?? 0}
          </div>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
            Profile mode: {profile?.source_mode === 'sample_fixture' ? '6M Sample' : 'Live'}
          </div>
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <h3 className="card-title">Top Priority Matches (Sorted by India-First Geo Tiers)</h3>
          <button type="button" className="btn" onClick={() => onNavigate('feed')}>
            View All ({jobs.length})
          </button>
        </div>
        {eligible.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', margin: 0 }}>
            No eligible roles scored yet. Seed the 6-month sample fixture or run Live Discovery & Matching.
          </p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {eligible.slice(0, 5).map((job) => (
              <div
                key={job.id}
                style={{
                  border: '1px solid var(--border)',
                  borderRadius: '10px',
                  padding: '12px 14px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: '12px',
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', marginBottom: '4px' }}>
                    <span className={`badge ${job.is_demo ? 'badge-demo' : 'badge-live'}`}>
                      {job.is_demo ? 'DEMO' : 'LIVE'}
                    </span>
                    <span className="badge badge-neutral">Tier {job.geo_tier}</span>
                    <span className="badge badge-live">
                      <CheckCircle2 size={12} /> Eligible
                    </span>
                  </div>
                  <strong>{job.canonical_title}</strong> · {job.employer_name} ({job.location_raw})
                </div>
                <div style={{ fontWeight: 700, color: 'var(--primary)' }}>
                  {job.match ? `${Math.round(job.match.overall_score)}% Fit` : 'Unscored'}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};
