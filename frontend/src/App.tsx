import { useCallback, useEffect, useState, useRef } from 'react';
import {
  Briefcase,
  Compass,
  FileCheck2,
  Menu,
  MessageSquareMore,
  Radar,
  Settings,
  Shield,
  Sparkles,
  UserCheck,
  X,
} from 'lucide-react';
import { api } from './api';
import { ApplicationsView } from './components/ApplicationsView';
import { BriefingView } from './components/BriefingView';
import { DiscoverySources } from './components/DiscoverySources';
import { InterviewsCommsView } from './components/InterviewsCommsView';
import { OpportunityFeed } from './components/OpportunityFeed';
import { ProfileOnboarding } from './components/ProfileOnboarding';
import { SystemSettings } from './components/SystemSettings';
import type {
  ApplicationData,
  CommunicationData,
  DailyBriefingData,
  JobItem,
  ProfileData,
  SystemStatus,
} from './types';

type Tab = 'briefing' | 'feed' | 'applications' | 'comms' | 'discovery' | 'profile' | 'settings';

export function App() {
  const [tab, setTab] = useState<Tab>(() =>
    new URLSearchParams(window.location.search).get('connected') === 'google' ? 'comms' : 'briefing',
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [applications, setApplications] = useState<ApplicationData[]>([]);
  const [communications, setCommunications] = useState<CommunicationData[]>([]);
  const [briefings, setBriefings] = useState<DailyBriefingData[]>([]);
  const [sources, setSources] = useState<Array<Record<string, unknown>>>([]);
  const [auditEvents, setAuditEvents] = useState<Array<Record<string, unknown>>>([]);

  const [includeDemo, setIncludeDemo] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [eligibilityFilter, setEligibilityFilter] = useState('');
  const [geoTierFilter, setGeoTierFilter] = useState('');
  const [workModeFilter, setWorkModeFilter] = useState('');
  const [sortBy, setSortBy] = useState<'geo_priority' | 'relevance'>('geo_priority');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [filters, setFilters] = useState<Record<string, string>>({ target_only: 'true' });
  const [revision, refresh] = useState(0);
  const [briefJobs, setBriefJobs] = useState<JobItem[]>([]);
  const [metrics, setMetrics] = useState<Record<string, number>>({});
  const menu = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!mobileOpen) return;
    document.querySelector<HTMLButtonElement>('.sidebar .btn')?.focus();
    const close = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMobileOpen(false);
        menu.current?.focus();
      }
    };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [mobileOpen]);
  useEffect(() => {
    if (tab !== 'feed') return;
    let active = true;
    setLoading(true);
    const timer = setTimeout(() => {
      api
        .listJobs({
          include_demo: includeDemo,
          q: searchQuery,
          eligibility: eligibilityFilter,
          geo_tier: geoTierFilter,
          work_mode: workModeFilter,
          sort_by: sortBy,
          offset: page * 15,
          limit: 15,
          ...filters,
        })
        .then((res) => {
          if (active) {
            setJobs(res.items);
            setTotal(res.total);
          }
        })
        .catch((e) => {
          if (active) setError(e.message);
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 160);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [
    tab,
    revision,
    includeDemo,
    searchQuery,
    eligibilityFilter,
    geoTierFilter,
    workModeFilter,
    sortBy,
    page,
    filters,
  ]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [st, prof, jobResp, apps, comms, srcs, audits, brfs, metrics] = await Promise.all([
        api.getStatus(),
        api.getProfile(),
        api.listJobs({ eligibility: 'eligible', target_only: true, limit: 5 }),
        api.listApplications(),
        api.listCommunications(),
        api.listSources(),
        api.getAudit(),
        api.getBriefings(),
        api.getMatchingMetrics(),
      ]);
      setStatus(st);
      setProfile(prof);
      setBriefJobs(jobResp.items);
      setMetrics({ eligible: jobResp.total, stretch: Number(metrics.stretch_roles || 0) });
      refresh((r) => r + 1);
      setApplications(apps);
      setCommunications(comms);
      setSources(srcs);
      setAuditEvents(audits);
      setBriefings(brfs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to connect to CareerOS API');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const navItems: Array<{ id: Tab; label: string; icon: typeof Briefcase; count?: number }> = [
    { id: 'briefing', label: 'Daily Briefing', icon: Sparkles },
    {
      id: 'feed',
      label: 'Opportunity Feed',
      icon: Compass,
      count: tab === 'feed' ? total : status?.counts.jobs_canonical,
    },
    {
      id: 'applications',
      label: 'Applications & Approvals',
      icon: FileCheck2,
      count: applications.length,
    },
    { id: 'comms', label: 'Interviews & Comms', icon: MessageSquareMore, count: communications.length },
    { id: 'discovery', label: 'Sources & Discovery', icon: Radar, count: sources.length },
    { id: 'profile', label: 'Career Profile', icon: UserCheck },
    { id: 'settings', label: 'Security & Ops', icon: Settings },
  ];

  return (
    <div className="app-shell">
      <a href="#workspace" className="skip">
        Skip to workspace
      </a>
      {mobileOpen && (
        <button aria-label="Dismiss menu" className="scrim" onClick={() => setMobileOpen(false)} />
      )}
      <aside className={`sidebar ${mobileOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="brand">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="brand-title">
              <Briefcase size={20} /> CareerOS AI
            </span>
            {mobileOpen && (
              <button
                type="button"
                className="btn"
                aria-label="Close navigation"
                onClick={() => setMobileOpen(false)}
              >
                <X size={16} />
              </button>
            )}
          </div>
          <span className="brand-sub">India-First Career Intelligence</span>
        </div>

        <nav className="nav-list">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                aria-current={tab === item.id ? 'page' : undefined}
                type="button"
                className={`nav-btn ${tab === item.id ? 'active' : ''}`}
                onClick={() => {
                  setTab(item.id);
                  window.scrollTo?.(0, 0);
                  setMobileOpen(false);
                }}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '9px' }}>
                  <Icon size={17} />
                  {item.label}
                </span>
                {item.count !== undefined && <span className="nav-count">{item.count}</span>}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
            <Shield size={15} /> Application safety
          </div>
          <div>Dry-run default: {status?.dry_run_default ? 'Enabled' : 'Disabled'}</div>
          <div>
            Live jobs: {status?.counts?.jobs_live ?? 0} · Demo: {status?.counts?.jobs_demo ?? 0}
          </div>
        </div>
      </aside>

      <div className="main-area" inert={mobileOpen}>
        <header className="topbar">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <button
              type="button"
              className="btn mobile-menu-btn"
              ref={menu}
              aria-expanded={mobileOpen}
              aria-label="Open navigation menu"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={18} />
            </button>
            <h1 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 700 }}>
              {navItems.find((n) => n.id === tab)?.label}
            </h1>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            {profile?.source_mode === 'sample_fixture' ? (
              <span className="badge badge-demo">Sample 6M Fixture</span>
            ) : (
              <span className="badge badge-live">
                {profile?.confirmed_by_user_at ? 'Confirmed profile' : 'Profile incomplete'}
              </span>
            )}
            <span className="badge badge-neutral">India · IST</span>
          </div>
        </header>

        <main id="workspace" className="content" tabIndex={-1}>
          {loading && !profile && (
            <div className="loading" role="status">
              Loading your workspace…
            </div>
          )}
          {error && (
            <div className="banner banner-error" role="alert">
              <span>{error}</span>
              {error.includes('authentication token') && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    sessionStorage.setItem(
                      'careeros_auth_token',
                      String(new FormData(e.currentTarget).get('token')),
                    );
                    void loadAll();
                  }}
                >
                  <input type="password" aria-label="Access token" name="token" required />
                  <button className="btn">Unlock</button>
                </form>
              )}
              <button type="button" className="btn" onClick={() => void loadAll()}>
                Retry
              </button>
            </div>
          )}

          {tab === 'briefing' && profile && (
            <BriefingView
              status={status}
              profile={profile}
              jobs={briefJobs}
              metrics={metrics}
              applications={applications}
              briefings={briefings}
              onNavigate={(t, query = '', eligibility = '') => {
                if (t === 'feed') {
                  setPage(0);
                  setSearchQuery(query);
                  setEligibilityFilter(eligibility);
                  setWorkModeFilter('');
                  setGeoTierFilter('');
                  setFilters({ target_only: 'true' });
                  setSortBy('geo_priority');
                }
                setTab(t);
              }}
              onRunMatching={async () => {
                await api.runMatching();
                await loadAll();
              }}
              onSeedDemo={async () => {
                await api.seedDemo();
                await api.runMatching();
                await loadAll();
              }}
            />
          )}

          {tab === 'feed' && (
            <OpportunityFeed
              jobs={jobs}
              total={total}
              page={page}
              setPage={setPage}
              filters={filters}
              setFilters={setFilters}
              loading={loading}
              includeDemo={includeDemo}
              onToggleDemo={(v) => {
                setPage(0);
                setIncludeDemo(v);
              }}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              eligibilityFilter={eligibilityFilter}
              onEligibilityFilterChange={setEligibilityFilter}
              geoTierFilter={geoTierFilter}
              onGeoTierFilterChange={setGeoTierFilter}
              workModeFilter={workModeFilter}
              onWorkModeFilterChange={setWorkModeFilter}
              sortBy={sortBy}
              onSortByChange={(v) => {
                setPage(0);
                setSortBy(v);
              }}
              onRefresh={loadAll}
              onShortlisted={loadAll}
            />
          )}

          {tab === 'applications' && (
            <ApplicationsView applications={applications} onRefresh={loadAll} />
          )}

          {tab === 'comms' && (
            <InterviewsCommsView
              applications={applications}
              communications={communications}
              onRefresh={loadAll}
            />
          )}

          {tab === 'discovery' && <DiscoverySources sources={sources} onDiscoveryCompleted={loadAll} />}

          {tab === 'profile' && profile && (
            <ProfileOnboarding profile={profile} onUpdated={setProfile} onReloadAll={loadAll} />
          )}

          {tab === 'settings' && (
            <SystemSettings
              status={status}
              auditEvents={auditEvents}
              profile={profile}
              onRefresh={loadAll}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
