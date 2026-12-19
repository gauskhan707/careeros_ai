import React, { useEffect, useState } from 'react';
import {
  ArrowUpRight,
  Radar,
  RefreshCw,
  Sparkles,
  BookmarkCheck,
  Layers3,
  Target,
  Briefcase,
  MapPin,
} from 'lucide-react';
import { api } from '../api';
import type { ApplicationData, DailyBriefingData, JobItem, ProfileData, SystemStatus } from '../types';
interface Props {
  metrics: Record<string, number>;
  status: SystemStatus | null;
  profile: ProfileData | null;
  jobs: JobItem[];
  applications: ApplicationData[];
  briefings: DailyBriefingData[];
  onNavigate: (
    tab: 'feed' | 'applications' | 'discovery' | 'profile',
    query?: string,
    eligibility?: string,
  ) => void;
  onRunMatching: () => Promise<void>;
  onSeedDemo: () => Promise<void>;
}

export const BriefingView: React.FC<Props> = ({
  status,
  metrics,
  profile,
  jobs,
  applications,
  briefings,
  onNavigate,
  onRunMatching,
  onSeedDemo,
}) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [decisionBrief, setDecisionBrief] = useState<Record<string, unknown> | null>(null);

  const loadDecisionBrief = async () => {
    try {
      const db = await api.getDecisionBrief();
      if (db.enabled) setDecisionBrief(db);
      else setDecisionBrief(null);
    } catch {
      setDecisionBrief(null);
    }
  };
  useEffect(() => {
    void loadDecisionBrief();
  }, [jobs.length, briefings.length]);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const pending = applications.filter((a) => a.approvals.some((p) => p.status === 'pending')).length;
  const latest = briefings[0];
  const alertKey = 'careeros.alert.' + latest?.created_at;
  const [dismissed, setDismissed] = useState('');
  const highlights = (latest?.highlights?.top_matches ?? []) as Array<{
    job_id: number;
    title: string;
    employer: string;
  }>;
  const date = new Date().toLocaleDateString('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    timeZone: 'Asia/Kolkata',
  });
  const cards = [
    { title: 'Eligible Matches', value: metrics.eligible, icon: Target, tab: 'feed' },
    { title: 'Stretch roles', value: metrics.stretch, icon: Layers3, tab: 'feed' },
    { title: 'Applications', value: applications.length, icon: Briefcase, tab: 'applications' },
    { title: 'Pending reviews', value: pending, icon: BookmarkCheck, tab: 'applications' },
  ] as const;
  return (
    <>
      <section className="welcome card">
        <div className="eyebrow">{date}</div>
        <h2>
          {profile?.confirmed_by_user_at ? 'Your search at a glance' : 'Start with your career profile'}
        </h2>
        <p>
          {profile?.confirmed_by_user_at
            ? `${status?.counts.jobs_live ?? 0} live listings stored · ${status?.counts.jobs_demo ?? 0} sample listings · ${status?.scheduler_enabled ? 'Daily search enabled' : 'Daily search off'}`
            : 'Upload a résumé, check the extracted details and choose which roles to look for.'}
        </p>
        <div className="actions">
          <button
            className="btn btn-primary"
            onClick={() => onNavigate(profile?.confirmed_by_user_at ? 'discovery' : 'profile')}
          >
            <Radar size={16} />
            {profile?.confirmed_by_user_at ? 'Find new roles' : 'Set up profile'}
          </button>
          {profile?.confirmed_by_user_at && (
            <button className="btn" disabled={busy} onClick={() => void run(onRunMatching)}>
              <RefreshCw size={15} /> Refresh matches
            </button>
          )}
          {!profile?.confirmed_by_user_at && profile?.version === 1 && !profile.resumes.length && (
            <button className="btn" disabled={busy} onClick={() => void run(onSeedDemo)}>
              <Sparkles size={15} /> Load 6M Sample Scenario
            </button>
          )}
        </div>
        <svg className="orbit" aria-hidden="true" viewBox="0 0 300 210">
          <g stroke="currentColor" fill="none">
            {[45, 70, 95, 120, 145].map((r) => (
              <circle key={r} cx="155" cy="105" r={r} />
            ))}
            <path d="M0 168 Q65 15 162 117 T304 32" strokeDasharray="5 4" strokeWidth="2" />
          </g>
          <g transform="translate(155,105) rotate(32)">
            <circle r="40" fill="#fff" />
            <path d="M0 -35L-13 0 0 35 13 0Z" fill="#10796c" />
            <path d="M0 35L-13 0H13Z" fill="#a2d6c8" />
            <circle r="5" fill="#fff" />
          </g>
          <circle cx="62" cy="87" r="7" fill="#ec9d5b" />
          <circle cx="245" cy="135" r="5" fill="#10796c" />
        </svg>
      </section>
      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}
      {latest && (
        <div role="status" className="banner banner-info">
          {latest.summary_text} {latest.partial_warnings.join(' · ')}
        </div>
      )}
      {latest &&
        profile?.preferences.notifications_enabled &&
        latest.notified_job_ids.length > 0 &&
        dismissed !== alertKey &&
        localStorage.getItem(alertKey) !== 'yes' && (
          <section className="card" role="status">
            <div className="card-header">
              <h2 className="card-title">
                New since your previous briefing · {latest.notified_job_ids.length}
              </h2>
              <button
                className="btn"
                onClick={() => {
                  localStorage.setItem(alertKey, 'yes');
                  setDismissed(alertKey);
                }}
              >
                Dismiss
              </button>
            </div>
            {highlights.map((h) => (
              <p key={h.job_id}>
                {h.title} · {h.employer}
              </p>
            ))}
          </section>
        )}
      {decisionBrief && (
        <section className="card" aria-label="Daily Decision Brief">
          <div className="card-header">
            <h2 className="card-title">
              Daily Decision Brief (F01 · {String(decisionBrief.count ?? 0)} fresh actionable roles)
            </h2>
          </div>
          {((decisionBrief.items as Array<Record<string, unknown>>) || []).map((item) => (
            <div
              key={String(item.job_id)}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '8px',
                borderBottom: '1px solid var(--border)',
                padding: '8px 0',
                fontSize: '0.84rem',
              }}
            >
              <div>
                <strong>{String(item.title)}</strong> · {String(item.employer)} (Tier {String(item.geo_tier)})
                <div style={{ color: 'var(--text-muted)' }}>
                  {String(item.strongest_evidence || '')} {item.biggest_blocker ? `· Gap: ${String(item.biggest_blocker)}` : ''}
                </div>
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    void api.actDecisionBrief(Number(item.job_id), 'snooze').then(() => loadDecisionBrief())
                  }
                >
                  Snooze
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    void api.actDecisionBrief(Number(item.job_id), 'reject').then(() => loadDecisionBrief())
                  }
                >
                  Reject
                </button>
              </div>
            </div>
          ))}
        </section>
      )}
      <div className="kpi-grid">
        {cards.map((c) => (
          <button
            key={c.title}
            className="kpi-card"
            onClick={() =>
              onNavigate(
                c.tab,
                '',
                c.title === 'Eligible Matches'
                  ? 'eligible'
                  : c.title === 'Stretch roles'
                    ? 'potentially_eligible'
                    : '',
              )
            }
          >
            <c.icon size={20} />
            <span className="kpi-label">{c.title}</span>
            <strong className="kpi-value">{c.value}</strong>
          </button>
        ))}
      </div>
      <section className="card shortlist">
        <div className="card-header">
          <div>
            <h2 className="card-title">Priority matches</h2>
            <small>Grouped by location preference · Fit scores are estimates</small>
          </div>
          <button className="btn" onClick={() => onNavigate('feed')}>
            Open feed <ArrowUpRight size={16} />
          </button>
        </div>
        {!jobs.length && (
          <p>
            No priority matches yet. Confirm your profile and run discovery to start reviewing roles.
          </p>
        )}
        {jobs.map((j) => (
          <button key={j.id} className="match-row" onClick={() => onNavigate('feed', j.canonical_title)}>
            <span className="monogram">{j.employer_name.slice(0, 2).toUpperCase()}</span>
            <span>
              <strong>{j.canonical_title}</strong>
              <small>
                {j.employer_name} · {j.is_demo ? 'Demo' : j.verification_status.replaceAll('_', ' ')}
              </small>
            </span>
            <span className="where">
              <MapPin size={14} /> {j.location_raw || 'Location unknown'} · Tier {j.geo_tier}
            </span>
            <span className="fit">{Math.round(j.match?.overall_score || 0)}% fit</span>
          </button>
        ))}
      </section>
    </>
  );
};
