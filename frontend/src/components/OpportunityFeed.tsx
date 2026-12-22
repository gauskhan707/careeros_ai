import React, { useState } from 'react';
import {
  ArrowLeft,
  BookmarkPlus,
  ExternalLink,
  Filter,
  MapPin,
  ShieldAlert,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react';
import { api } from '../api';
import type { JobItem } from '../types';
import { safeHref } from '../utils/safeHref';

interface Props {
  jobs: JobItem[];
  page: number;
  total: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  filters: Record<string, string>;
  setFilters: (value: Record<string, string>) => void;
  loading: boolean;
  includeDemo: boolean;
  onToggleDemo: (next: boolean) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  eligibilityFilter: string;
  onEligibilityFilterChange: (val: string) => void;
  geoTierFilter: string;
  onGeoTierFilterChange: (val: string) => void;
  workModeFilter: string;
  onWorkModeFilterChange: (val: string) => void;
  sortBy: 'geo_priority' | 'relevance';
  onSortByChange: (val: 'geo_priority' | 'relevance') => void;
  onRefresh: () => Promise<void>;
  onShortlisted: () => Promise<void>;
  shortlistedJobIds?: number[];
}

const GEO_TIER_LABELS: Record<number, string> = {
  1: 'Remote · India',
  2: 'Global Remote (Check Location)',
  3: 'Mumbai / Navi Mumbai / Thane',
  4: 'Pune',
  5: 'Hyderabad',
  6: 'Bengaluru',
  7: 'Delhi NCR',
  8: 'Other Indian Cities',
  9: 'Abroad Relocation / Visa',
};

export const OpportunityFeed: React.FC<Props> = ({
  jobs,
  total,
  page,
  setPage,
  filters,
  setFilters,
  loading,
  includeDemo,
  onToggleDemo,
  searchQuery,
  onSearchChange,
  eligibilityFilter,
  onEligibilityFilterChange,
  geoTierFilter,
  onGeoTierFilterChange,
  workModeFilter,
  onWorkModeFilterChange,
  sortBy,
  onSortByChange,
  onRefresh,
  onShortlisted,
  shortlistedJobIds = [],
}) => {
  const [selection, setSelectedJob] = useState<JobItem | null>(null);
  const selectedJob = jobs.find((job) => job.id === selection?.id);
  const shortlistedSet = React.useMemo(() => new Set(shortlistedJobIds), [shortlistedJobIds]);
  const [filtersOpen, setFiltersOpen] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth > 900 : true,
  );
  const details = React.useRef<HTMLElement>(null);
  const listTop = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    if (!selectedJob) return;
    details.current?.focus({ preventScroll: true });
    if (typeof window !== 'undefined' && window.innerWidth <= 1110) {
      requestAnimationFrame(() => {
        details.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      });
    }
  }, [selectedJob?.id]);
  const [batchIds, setBatchIds] = useState<number[]>([]);

  const [actionMsg, setActionMsg] = useState('');
  const pageSize = 15;

  const pagedJobs = jobs;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const toggleBatch = (id: number) => {
    setBatchIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleShortlist = async (ids: number[]) => {
    if (ids.length === 0) return;
    try {
      for (const id of ids) {
        await api.shortlistJob(id);
      }
      setBatchIds([]);
      setActionMsg(`Shortlisted ${ids.length} role(s) into Applications queue.`);
      await onShortlisted();
    } catch (e) {
      setActionMsg(String(e));
    }
  };

  const handleFeedback = async (jobId: number, signal: string) => {
    try {
      await api.sendFeedback(jobId, signal);
      await api.runMatching();
      await onRefresh();
      setActionMsg(`Recorded feedback (${signal}) and updated matching calibration.`);
    } catch (e) {
      setActionMsg(String(e));
    }
  };

  const handleBatchFeedback = async (ids: number[], signal: 'thumbs_up' | 'dismiss') => {
    if (ids.length === 0) return;
    try {
      for (const id of ids) {
        await api.sendFeedback(id, signal);
      }
      await api.runMatching();
      setBatchIds([]);
      await onRefresh();
      setActionMsg(`Applied '${signal}' across ${ids.length} selected role(s) and updated matching.`);
    } catch (e) {
      setActionMsg(String(e));
    }
  };

  const allVisibleSelected = pagedJobs.length > 0 && pagedJobs.every((j) => batchIds.includes(j.id));

  const formatGeoBadge = (job: JobItem): string => {
    if (job.geo_tier === 2) {
      if (job.remote_scope === 'country_restricted') return 'Global Remote · Country Restricted';
      if (job.remote_scope === 'timezone_restricted') return 'Global Remote · Timezone Restricted';
      if (job.remote_scope === 'global_remote_india_eligible') return 'Global Remote · India Eligible';
      return 'Global Remote · Check Location Rule';
    }
    return GEO_TIER_LABELS[job.geo_tier] || `Priority #${job.geo_tier}`;
  };
  const activeFilterCount = [
    eligibilityFilter,
    geoTierFilter,
    workModeFilter,
    includeDemo ? 'demo' : '',
    filters.queue,
    filters.employment_type,
    filters.max_years,
    filters.freshness_days,
    filters.target_only,
    filters.salary_known,
    filters.verified_only,
  ].filter(Boolean).length;

  const renderJobCard = (job: JobItem) => {
    const isChecked = batchIds.includes(job.id);
    const isSaved = shortlistedSet.has(job.id);
    const statusLabel =
      job.verification_status === 'verified_open'
        ? 'Verified open'
        : job.verification_status === 'probably_open'
          ? 'Likely open'
          : job.verification_status.replaceAll('_', ' ');
    return (
      <article
        key={job.id}
        className="card job-card"
        style={{
          cursor: 'pointer',
          borderColor: selectedJob?.id === job.id ? 'var(--primary)' : undefined,
        }}
        onClick={() => setSelectedJob(job)}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', gap: '10px', alignItems: 'flex-start', flex: '1 1 260px' }}>
            <label className="card-check-wrap" onClick={(e) => e.stopPropagation()}>
              <input
                type="checkbox"
                aria-label={`Select ${job.canonical_title}`}
                checked={isChecked}
                onChange={() => toggleBatch(job.id)}
              />
            </label>
            <div>
              <div
                style={{
                  display: 'flex',
                  gap: '6px',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  marginBottom: '6px',
                }}
              >
                <span className={`badge ${job.is_demo ? 'badge-demo' : job.verification_status === 'verified_open' ? 'badge-live' : 'badge-neutral'}`}>
                  {job.is_demo ? 'Sample' : statusLabel}
                </span>
                {job.is_lead && <span className="badge badge-warn">Web Lead</span>}
                {isSaved && <span className="badge badge-live">Saved</span>}
                <span className="badge badge-neutral">{formatGeoBadge(job)}</span>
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
                    {job.eligibility.status === 'potentially_eligible'
                      ? 'Close Fit'
                      : job.eligibility.status.replace('_', ' ')}
                    {job.eligibility.is_stretch_role ? ' · Stretch' : ''}
                  </span>
                )}
              </div>
              <h3 style={{ margin: '0 0 2px', fontSize: '1.03rem' }}>
                <button
                  type="button"
                  className="title-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    setSelectedJob(job);
                  }}
                >
                  {job.canonical_title}
                </button>
              </h3>
              <small>
                {job.is_demo && statusLabel + ' · '}
                {job.posted_at
                  ? new Date(job.posted_at).toLocaleDateString('en-IN')
                  : 'Date unknown'}{' '}
                · {job.employment_type.replaceAll('_', ' ')}
              </small>
              <div
                style={{
                  fontSize: '0.88rem',
                  color: 'var(--text-muted)',
                  display: 'flex',
                  gap: '12px',
                  flexWrap: 'wrap',
                  marginTop: '2px',
                }}
              >
                <span>{job.employer_name}</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                  <MapPin size={14} /> {job.location_raw || 'Unknown location'}
                </span>
              </div>
              {job.match && (
                <p style={{ margin: '6px 0 0', fontSize: '0.83rem', color: 'var(--text-muted)' }}>
                  <strong>Matched:</strong> {job.match.matched_skills.slice(0, 5).join(', ') || 'None'}
                  {job.match.skill_gaps.length > 0 &&
                    ` · Missing: ${job.match.skill_gaps.slice(0, 3).join(', ')}`}
                </p>
              )}
            </div>
          </div>

          <div
            className="job-card-aside"
            style={{
              textAlign: 'right',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'flex-end',
              gap: '6px',
            }}
          >
            {job.match ? (
              <div>
                <div style={{ fontSize: '1.3rem', fontWeight: 750, color: 'var(--primary)' }}>
                  {Math.round(job.match.overall_score)}%
                </div>
                <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)' }}>Match Score</div>
              </div>
            ) : (
              <span className="badge badge-neutral">Not scored</span>
            )}
            <button
              type="button"
              className="btn"
              onClick={(e) => {
                e.stopPropagation();
                void handleShortlist([job.id]);
              }}
            >
              <BookmarkPlus size={14} /> {isSaved ? 'Shortlisted' : 'Shortlist'}
            </button>
          </div>
        </div>
      </article>
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {actionMsg && (
        <div className="banner banner-info" role="status">
          <span>{actionMsg}</span>
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Matched Jobs ({total})</h2>
            <p style={{ margin: '3px 0 0', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
              Best location and eligibility matches appear first. Tap any job card to inspect fit details.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            {pagedJobs.length > 0 && (
              <button
                type="button"
                className="btn"
                onClick={() =>
                  setBatchIds(allVisibleSelected ? [] : pagedJobs.map((j) => j.id))
                }
              >
                {allVisibleSelected ? 'Clear Selection' : `Select Page (${pagedJobs.length})`}
              </button>
            )}
            {batchIds.length > 0 && (
              <>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void handleShortlist(batchIds)}
                >
                  <BookmarkPlus size={15} /> Save Selected ({batchIds.length})
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleBatchFeedback(batchIds, 'thumbs_up')}
                >
                  <ThumbsUp size={15} /> Like Selected ({batchIds.length})
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleBatchFeedback(batchIds, 'dismiss')}
                >
                  <ThumbsDown size={15} /> Hide Selected ({batchIds.length})
                </button>
              </>
            )}
            <button
              type="button"
              className="btn"
              aria-expanded={filtersOpen}
              onClick={() => setFiltersOpen((o) => !o)}
            >
              <Filter size={15} /> Filters{activeFilterCount ? ` (${activeFilterCount})` : ''}
            </button>
            <button type="button" className="btn" onClick={() => void onRefresh()} disabled={loading}>
              Refresh
            </button>
          </div>
        </div>

        <div className="filter-grid" style={{ marginTop: '8px' }}>
          <div className="field">
            <label htmlFor="feed-search">Search Jobs, Companies, or Cities</label>
            <input
              id="feed-search"
              type="search"
              placeholder="Data Scientist, RAG, Mumbai..."
              value={searchQuery}
              onChange={(e) => {
                setPage(0);
                onSearchChange(e.target.value);
              }}
            />
          </div>
          <div className="field">
            <label htmlFor="feed-sort">Sort Order</label>
            <select
              id="feed-sort"
              value={sortBy}
              onChange={(e) => onSortByChange(e.target.value as 'geo_priority' | 'relevance')}
            >
              <option value="geo_priority">Best Priority Order</option>
              <option value="relevance">Highest Match Score</option>
            </select>
          </div>
        </div>

        <div className="quick-chips" aria-label="Quick filters">
          <button
            type="button"
            className={`chip-btn ${!eligibilityFilter && !workModeFilter && !filters.queue ? 'selected' : ''}`}
            onClick={() => {
              setPage(0);
              onEligibilityFilterChange('');
              onWorkModeFilterChange('');
              onGeoTierFilterChange('');
              setFilters({});
            }}
          >
            All Jobs
          </button>
          <button
            type="button"
            className={`chip-btn ${eligibilityFilter === 'eligible' ? 'selected' : ''}`}
            onClick={() => {
              setPage(0);
              onEligibilityFilterChange(eligibilityFilter === 'eligible' ? '' : 'eligible');
            }}
          >
            Eligible Only
          </button>
          <button
            type="button"
            className={`chip-btn ${workModeFilter === 'remote' ? 'selected' : ''}`}
            onClick={() => {
              setPage(0);
              onWorkModeFilterChange(workModeFilter === 'remote' ? '' : 'remote');
            }}
          >
            Remote Only
          </button>
          <button
            type="button"
            className={`chip-btn ${filters.queue === 'india' ? 'selected' : ''}`}
            onClick={() => {
              setPage(0);
              setFilters({ ...filters, queue: filters.queue === 'india' ? '' : 'india' });
            }}
          >
            India Roles
          </button>
        </div>

        {filtersOpen && (
          <div className="filter-grid" style={{ marginTop: '12px', paddingTop: '12px', borderTop: '1px solid var(--border)' }}>
            <div className="field">
              <label htmlFor="feed-elig">Eligibility Filter</label>
              <select
                id="feed-elig"
                value={eligibilityFilter}
                onChange={(e) => {
                  setPage(0);
                  onEligibilityFilterChange(e.target.value);
                }}
              >
                <option value="">All Eligibility States</option>
                <option value="eligible">Eligible</option>
                <option value="potentially_eligible">Close Fit / Stretch</option>
                <option value="unknown">Unknown Eligibility</option>
                <option value="ineligible">Not Eligible</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="feed-tier">Location Priority</label>
              <select
                id="feed-tier"
                value={geoTierFilter}
                onChange={(e) => {
                  setPage(0);
                  onGeoTierFilterChange(e.target.value);
                }}
              >
                <option value="">All Locations</option>
                {Object.entries(GEO_TIER_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="feed-mode">Work Mode</label>
              <select
                id="feed-mode"
                value={workModeFilter}
                onChange={(e) => {
                  setPage(0);
                  onWorkModeFilterChange(e.target.value);
                }}
              >
                <option value="">All Modes</option>
                <option value="remote">Remote</option>
                <option value="hybrid">Hybrid</option>
                <option value="onsite">Onsite</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="feed-queue">Region</label>
              <select
                id="feed-queue"
                value={filters.queue || ''}
                onChange={(e) => {
                  setPage(0);
                  setFilters({ ...filters, queue: e.target.value });
                }}
              >
                <option value="">All Regions</option>
                <option value="india">India Jobs</option>
                <option value="remote_worldwide">Global Remote</option>
                <option value="international">Relocation Abroad</option>
                <option value="leads">Web Search Leads</option>
              </select>
            </div>
            {Object.entries({
              employment_type: ['Job type', 'full_time', 'internship', 'contract', 'freelance'],
              max_years: ['Experience required', '0', '1', '2', '3', '5'],
              freshness_days: ['Posted within', '1', '7', '14', '30'],
            }).map(([key, [label, ...values]]) => (
              <div className="field" key={key}>
                <label htmlFor={key}>{label}</label>
                <select
                  id={key}
                  value={filters[key] || ''}
                  onChange={(e) => {
                    setPage(0);
                    setFilters({ ...filters, [key]: e.target.value });
                  }}
                >
                  <option value="">Any</option>
                  {values.map((v) => (
                    <option key={v} value={v}>
                      {key === 'freshness_days'
                        ? v + ' days'
                        : key === 'max_years'
                          ? 'Up to ' + v + ' years'
                          : v.replaceAll('_', ' ')}
                    </option>
                  ))}
                </select>
              </div>
            ))}
            <label className="check">
              <input
                type="checkbox"
                checked={includeDemo}
                onChange={(e) => onToggleDemo(e.target.checked)}
              />
              Show sample jobs
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={!!filters.target_only}
                onChange={(e) => {
                  setPage(0);
                  setFilters({ ...filters, target_only: e.target.checked ? 'true' : '' });
                }}
              />
              Target roles only
            </label>
            {['salary_known', 'verified_only'].map((k) => (
              <label key={k} className="check">
                <input
                  type="checkbox"
                  checked={!!filters[k]}
                  onChange={(e) => {
                    setPage(0);
                    setFilters({ ...filters, [k]: e.target.checked ? 'true' : '' });
                  }}
                />
                {k === 'salary_known' ? 'Salary shown' : 'Verified open'}
              </label>
            ))}
          </div>
        )}
      </section>

      {loading ? (
        <div className="card" role="status">
          Loading jobs...
        </div>
      ) : pagedJobs.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0, color: 'var(--text-muted)' }}>
            No jobs match your filters. Clear filters above, load the sample scenario in My Profile, or
            search new job boards in Job Sources.
          </p>
        </div>
      ) : (
        <div className={`feed-layout ${selectedJob ? 'with-detail' : ''}`}>
          <div ref={listTop} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {pagedJobs.map((job, i) => (
              <React.Fragment key={job.id}>
                {sortBy === 'geo_priority' && job.geo_tier !== jobs[i - 1]?.geo_tier && (
                  <h3 className="group-title">
                    {job.geo_tier === 2
                      ? 'Global Remote (Check Country Restrictions)'
                      : GEO_TIER_LABELS[job.geo_tier]}
                  </h3>
                )}
                {renderJobCard(job)}
              </React.Fragment>
            ))}
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                paddingTop: '6px',
              }}
            >
              <button
                type="button"
                className="btn"
                disabled={page === 0}
                onClick={() => setPage((p) => p - 1)}
              >
                Previous
              </button>
              <span style={{ fontSize: '0.86rem', color: 'var(--text-muted)' }}>
                Page {page + 1} of {totalPages}
              </span>
              <button
                type="button"
                className="btn"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </button>
            </div>
          </div>

          {selectedJob && (
            <aside
              ref={details}
              tabIndex={-1}
              className="card detail"
              aria-label="Selected job evidence panel"
            >
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="btn mobile-only-btn"
                    onClick={() => listTop.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })}
                  >
                    <ArrowLeft size={14} /> Back to Jobs
                  </button>
                  <h3 className="card-title">{selectedJob.canonical_title}</h3>
                </div>
                <button type="button" className="btn" onClick={() => setSelectedJob(null)}>
                  Close
                </button>
              </div>
              <p style={{ marginTop: 0, color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                {selectedJob.employer_name} · {selectedJob.location_raw}
              </p>

              {selectedJob.official_apply_url && !selectedJob.is_demo && (() => {
                const safeApply = safeHref(selectedJob.official_apply_url);
                return safeApply ? (
                  <a
                    className="btn btn-primary"
                    target="_blank"
                    rel="noopener noreferrer"
                    href={safeApply}
                  >
                    Open application page <ExternalLink size={14} />
                  </a>
                ) : (
                  <span className="badge badge-danger">Unsafe link blocked</span>
                );
              })()}
              <details style={{ margin: '12px 0' }}>
                <summary>Read posting</summary>
                <pre tabIndex={0}>
                  {selectedJob.description_sanitized ||
                    'No description provided. See the original listing before applying.'}
                </pre>
              </details>
              <div className="fact-box">
                <strong>{selectedJob.verification_status.replaceAll('_', ' ')}</strong>
                <div>
                  {selectedJob.verified_at
                    ? 'Checked ' +
                      new Date(selectedJob.verified_at).toLocaleDateString('en-IN', {
                        timeZone: 'Asia/Kolkata',
                      })
                    : 'Confirm availability on the source page'}
                </div>
                <div>
                  {selectedJob.salary_known
                    ? [
                        selectedJob.salary_currency,
                        selectedJob.salary_min,
                        '–',
                        selectedJob.salary_max,
                        selectedJob.salary_period,
                      ].join(' ')
                    : 'Pay undisclosed'}
                </div>
                {selectedJob.match?.skill_gaps.length ? (
                  <p>Skill gaps · {selectedJob.match.skill_gaps.join(', ')}</p>
                ) : null}
                {selectedJob.eligibility?.missing_requirements.map((r) => (
                  <p key={r}>{r}</p>
                ))}
                {selectedJob.eligibility?.uncertain_fields.map((r) => (
                  <p key={r}>{r}</p>
                ))}
                {selectedJob.match?.evidence_citations.map((c, i) => (
                  <div key={i}>
                    {c.claim} · {c.source}
                  </div>
                ))}
              </div>
              {selectedJob.injection_flags.length > 0 && (
                <div className="banner banner-error" style={{ marginBottom: '12px' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                    <ShieldAlert size={16} /> Untrusted text detected. Review the original carefully.
                  </span>
                </div>
              )}

              {selectedJob.match && (
                <div
                  style={{
                    marginBottom: '14px',
                    padding: '12px',
                    background: 'var(--surface-muted)',
                    borderRadius: '10px',
                  }}
                >
                  <div style={{ fontWeight: 700, marginBottom: '8px' }}>
                    Match Breakdown ({Math.round(selectedJob.match.overall_score)}% Overall Fit)
                  </div>
                  {selectedJob.match.strongest_evidence && (
                    <div style={{ fontSize: '0.82rem', marginBottom: '4px' }}>
                      <strong>Strongest evidence:</strong> {selectedJob.match.strongest_evidence}
                    </div>
                  )}
                  {selectedJob.match.biggest_blocker && (
                    <div style={{ fontSize: '0.82rem', marginBottom: '8px', color: 'var(--warn)' }}>
                      <strong>Biggest blocker:</strong> {selectedJob.match.biggest_blocker}
                    </div>
                  )}
                  {(
                    [
                      ['Skills', selectedJob.match.skills_score],
                      ['Experience', selectedJob.match.experience_score],
                      ['Portfolio & Projects', selectedJob.match.portfolio_score],
                      ['Role Alignment', selectedJob.match.alignment_score],
                      selectedJob.match.score_version.startsWith('dsml')
                        ? ['Freshness & Employer', selectedJob.match.freshness_employer_score ?? 0]
                        : ['Location', selectedJob.match.location_score],
                    ] as Array<[string, number]>
                  ).map(([lbl, val]) => (
                    <div key={lbl} style={{ marginBottom: '6px' }}>
                      <div
                        style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem' }}
                      >
                        <span>{lbl}</span>
                        <span>{Math.round(val)}%</span>
                      </div>
                      <div className="score-bar-track">
                        <div className="score-bar-fill" style={{ width: `${Math.min(100, val)}%` }} />
                      </div>
                    </div>
                  ))}
                  <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '8px' }}>
                    {selectedJob.match.salary_uncertainty_note}
                  </div>
                  <div style={{ fontSize: '0.82rem', marginTop: '6px' }}>
                    <strong>Next Action:</strong> {selectedJob.match.next_action}
                  </div>
                </div>
              )}

              {selectedJob.legal_eligibility &&
                Object.keys(selectedJob.legal_eligibility).length > 0 && (
                  <div style={{ marginBottom: '12px' }}>
                    <strong style={{ fontSize: '0.88rem' }}>
                      Geography, Payroll, Visa & Relocation Signals:
                    </strong>
                    <ul style={{ paddingLeft: '18px', margin: '6px 0', fontSize: '0.82rem' }}>
                      {(['india_eligible', 'payroll', 'timezone', 'relocation', 'visa_sponsorship'] as const).map(
                        (ax) => {
                          const axis = selectedJob.legal_eligibility?.[ax];
                          if (!axis || typeof axis !== 'object') return null;
                          return (
                            <li key={ax}>
                              <strong>{ax.replaceAll('_', ' ')}:</strong>{' '}
                              {String(axis.status || 'unknown')}
                              {axis.evidence ? ` — ${String(axis.evidence)}` : ''}
                            </li>
                          );
                        },
                      )}
                    </ul>
                  </div>
                )}

              {selectedJob.eligibility && (
                <div style={{ marginBottom: '12px' }}>
                  <strong style={{ fontSize: '0.88rem' }}>
                    Mandatory Eligibility Checks & Evidence:
                  </strong>
                  <ul style={{ paddingLeft: '18px', margin: '6px 0', fontSize: '0.83rem' }}>
                    {selectedJob.eligibility.mandatory_checks.map((c, idx) => (
                      <li key={idx}>
                        <strong>{c.constraint}:</strong> {c.outcome} — <em>"{c.evidence_quote}"</em>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {selectedJob.match && selectedJob.match.learning_recommendations.length > 0 && (
                <div style={{ marginBottom: '12px' }}>
                  <strong style={{ fontSize: '0.88rem' }}>
                    Gap Recommendations (No Credential Inflation):
                  </strong>
                  <ul style={{ paddingLeft: '18px', margin: '6px 0', fontSize: '0.83rem' }}>
                    {selectedJob.match.learning_recommendations.map((lr, idx) => (
                      <li key={idx}>{lr}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '12px' }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void handleShortlist([selectedJob.id])}
                >
                  <BookmarkPlus size={14} /> Shortlist & Prepare
                </button>
                <button
                  type="button"
                  className="btn"
                  aria-label="Thumbs up match"
                  onClick={() => void handleFeedback(selectedJob.id, 'thumbs_up')}
                >
                  <ThumbsUp size={14} /> Good Fit
                </button>
                <button
                  type="button"
                  className="btn"
                  aria-label="Thumbs down match"
                  onClick={() => void handleFeedback(selectedJob.id, 'thumbs_down')}
                >
                  <ThumbsDown size={14} /> Poor Fit
                </button>
              </div>

              <p style={{ fontSize: '0.86rem', whiteSpace: 'pre-wrap' }}>
                {selectedJob.description_sanitized}
              </p>

              <div style={{ marginTop: '10px', fontSize: '0.84rem' }}>
                <strong>Sources ({selectedJob.sources.length}):</strong>
                <ul style={{ paddingLeft: '18px', margin: '4px 0' }}>
                  {selectedJob.sources.map((s, i) => {
                    const safeSrc = safeHref(s.source_url);
                    return (
                      <li key={i}>
                        {s.source_name} —{' '}
                        {safeSrc ? (
                          <a href={safeSrc} target="_blank" rel="noopener noreferrer">
                            Original Link <ExternalLink size={12} />
                          </a>
                        ) : (
                          <span>[Unsafe link blocked]</span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
            </aside>
          )}
        </div>
      )}
    </div>
  );
};
