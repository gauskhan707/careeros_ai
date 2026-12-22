import { useCallback, useEffect, useState, useRef } from 'react';
import {
  Briefcase,
  Compass,
  FileCheck2,
  LockKeyhole,
  Menu,
  MessageSquareMore,
  Radar,
  Settings,
  Shield,
  Sparkles,
  UserCheck,
  X,
} from 'lucide-react';
import { api, LockedWorkspace } from './api';
import { WorkspaceAccess } from './components/WorkspaceAccess';
import { PublicJobs } from './components/PublicJobs';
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
  const [access, setAccess] = useState<'checking' | 'locked' | 'rejected' | 'offline' | 'open'>('checking');
  const [initial, setInitial] = useState<SystemStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const checkAccess = useCallback(async () => {
    setBusy(true);
    try {
      setInitial(await api.getStatus());
      setAccess('open');
    } catch (err) {
      if (!(err instanceof LockedWorkspace)) setAccess('offline');
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    const lock = (event: Event) => {
      setInitial(null);
      setAccess((event as CustomEvent<boolean>).detail ? 'rejected' : 'locked');
    };
    window.addEventListener('careeros-locked', lock);
    void checkAccess();
    return () => window.removeEventListener('careeros-locked', lock);
  }, [checkAccess]);
  if (access === 'open' && initial) return initial.jobs_only ? <PublicJobs /> : <Workspace initial={initial} />;
  return <WorkspaceAccess state={access} busy={busy} checkAccess={checkAccess} />;
}

function Workspace({ initial }: { initial: SystemStatus }) {
  const [tab, setTab] = useState<Tab>(() =>
    new URLSearchParams(window.location.search).get('connected') === 'google' ? 'comms' : 'briefing',
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const [status, setStatus] = useState<SystemStatus>(initial);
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
    document.querySelector<HTMLButtonElement>('.primary-nav .drawer-header .btn')?.focus();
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

  const loadAll = useCallback(async (first = false) => {
    setLoading(true);
    setError('');
    try {
      const [st, prof, jobResp, apps, comms, srcs, audits, brfs, metrics] = await Promise.allSettled([
        first ? initial : api.getStatus(),
        api.getProfile(),
        api.listJobs({ eligibility: 'eligible', target_only: true, limit: 5 }),
        api.listApplications(),
        api.listCommunications(),
        api.listSources(),
        api.getAudit(),
        api.getBriefings(),
        api.getMatchingMetrics(),
      ]);
      const sections = ['status', 'profile', 'jobs', 'applications', 'inbox', 'sources', 'activity', 'briefings', 'matching'];
      const failed = [st, prof, jobResp, apps, comms, srcs, audits, brfs, metrics]
        .flatMap((result, i) => result.status === 'rejected' ? [sections[i]] : []);
      if (failed.length) setError('Could not refresh ' + failed.join(', ') + '. Some information may be out of date.');
      if (st.status === 'fulfilled') setStatus(st.value);
      if (prof.status === 'fulfilled') setProfile(prof.value);
      if (jobResp.status === 'fulfilled') setBriefJobs(jobResp.value.items);
      setMetrics((prev) => ({
        ...prev,
        ...(jobResp.status === 'fulfilled' ? { eligible: jobResp.value.total } : {}),
        ...(metrics.status === 'fulfilled' ? { stretch: Number(metrics.value.stretch_roles || 0) } : {}),
      }));
      refresh((r) => r + 1);
      if (apps.status === 'fulfilled') setApplications(apps.value);
      if (comms.status === 'fulfilled') setCommunications(comms.value);
      if (srcs.status === 'fulfilled') setSources(srcs.value);
      if (audits.status === 'fulfilled') setAuditEvents(audits.value);
      if (brfs.status === 'fulfilled') setBriefings(brfs.value);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to connect to CareerOS API');
    } finally {
      setLoading(false);
    }
  }, [initial]);

  useEffect(() => {
    void loadAll(true);
  }, [loadAll]);

  const hasActiveFeedFilter = Boolean(
    searchQuery || eligibilityFilter || geoTierFilter || workModeFilter || Object.values(filters).some(Boolean),
  );
  const jobCountBadge =
    tab === 'feed' && hasActiveFeedFilter
      ? total
      : ((includeDemo ? status?.counts?.jobs_canonical : status?.counts?.jobs_live) ??
        status?.counts?.jobs_canonical ??
        total);

  const navItems: Array<{
    id: Tab;
    label: string;
    heading: string;
    subtitle: string;
    icon: typeof Briefcase;
    count?: number;
  }> = [
    {
      id: 'briefing',
      label: 'Today',
      heading: "Today's Overview",
      subtitle: 'See your setup progress, quick picks, and top matching jobs.',
      icon: Sparkles,
    },
    {
      id: 'feed',
      label: 'Jobs',
      heading: 'Matched Jobs',
      subtitle: 'Browse personalized job matches, check requirements, and save roles to apply.',
      icon: Compass,
      count: jobCountBadge,
    },
    {
      id: 'applications',
      label: 'Applications',
      heading: 'My Applications',
      subtitle: 'Prepare your tailored resume, answer questions, and track every submission.',
      icon: FileCheck2,
      count: applications.length,
    },
    {
      id: 'comms',
      label: 'Inbox & Interviews',
      heading: 'Inbox & Interviews',
      subtitle: 'Sync read-only Gmail & Calendar updates, log replies, and prepare for interviews.',
      icon: MessageSquareMore,
      count: communications.length,
    },
    {
      id: 'discovery',
      label: 'Job Sources',
      heading: 'Job Sources',
      subtitle: 'Find fresh roles from verified job boards or import a specific job link.',
      icon: Radar,
      count: sources.length,
    },
    {
      id: 'profile',
      label: 'My Profile',
      heading: 'My Profile',
      subtitle: 'Upload your resume, choose target roles and cities, and verify your experience.',
      icon: UserCheck,
    },
    {
      id: 'settings',
      label: 'Settings',
      heading: 'Settings & Safety',
      subtitle: 'Control your daily auto-search schedule, encrypted backups, and privacy limits.',
      icon: Settings,
    },
  ];
  const activeNav = navItems.find((n) => n.id === tab) ?? navItems[0];
  const switchTab = (next: Tab) => {
    setTab(next);
    window.scrollTo?.(0, 0);
    setMobileOpen(false);
  };

  return (
    <div className="app-shell">
      <a href="#workspace" className="skip">
        Skip to workspace
      </a>
      {mobileOpen && (
        <button aria-label="Dismiss menu" className="scrim" onClick={() => setMobileOpen(false)} />
      )}
      <header className={`upper-bar ${mobileOpen ? 'menu-open' : ''}`}>
        <div className="upper-bar-inner">
          <div className="upper-left">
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
            <button
              type="button"
              className="brand-btn"
              onClick={() => switchTab('briefing')}
            >
              <span className="brand-mark">
                <Briefcase size={18} />
              </span>
              <span>
                <strong className="brand-name">CareerOS AI</strong>
                <span className="brand-tag">Career Hub</span>
              </span>
            </button>
            <span className="mobile-active-tab">{activeNav.label}</span>
          </div>

          <nav className={`primary-nav ${mobileOpen ? 'open' : ''}`} aria-label="Primary navigation">
            <div className="drawer-header">
              <div>
                <div className="brand-name" style={{ color: '#fff' }}>Menu</div>
                <div className="brand-sub">India Career Hub</div>
              </div>
              <button
                type="button"
                className="btn"
                aria-label="Close navigation"
                onClick={() => setMobileOpen(false)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="nav-list">
              {navItems.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    aria-current={tab === item.id ? 'page' : undefined}
                    type="button"
                    className={`nav-btn ${tab === item.id ? 'active' : ''}`}
                    onClick={() => switchTab(item.id)}
                  >
                    <span className="nav-btn-label">
                      <Icon size={16} />
                      <span>{item.label}</span>
                    </span>
                    {item.count !== undefined && <span className="nav-count">{item.count}</span>}
                  </button>
                );
              })}
            </div>
            <div className="drawer-footer">
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
                <Shield size={15} /> Practice Mode: {status?.dry_run_default ? 'ON' : 'OFF'}
              </div>
              <div>Never auto-applies without your approval.</div>
              <div>
                Live jobs: {status?.counts?.jobs_live ?? 0} · Sample: {status?.counts?.jobs_demo ?? 0}
              </div>
            </div>
          </nav>

          <div className="header-status">
            {profile?.source_mode === 'sample_fixture' ? (
              <span className="badge badge-demo">Sample 6M Fixture</span>
            ) : (
              <span className={`badge ${profile?.confirmed_by_user_at ? 'badge-live' : 'badge-warn'}`}>
                {profile?.confirmed_by_user_at ? 'Profile Ready' : 'Setup Needed'}
              </span>
            )}
            <span className="badge badge-neutral hide-xs" title="Practice mode prevents external auto-submitting">
              <Shield size={12} /> {status?.dry_run_default ? 'Safe Mode ON' : 'IST'}
            </span>
          </div>
        </div>
      </header>

      <div className="main-area" inert={mobileOpen}>
        <main id="workspace" className="content" tabIndex={-1}>
          <div className="page-intro-bar">
            <div>
              <h1 className="page-title">{activeNav.heading}</h1>
              <p className="page-subtitle">{activeNav.subtitle}</p>
            </div>
            {sessionStorage.getItem('careeros_auth_token') && (
              <button type="button" className="btn" aria-label="Lock workspace" onClick={() => {
                sessionStorage.removeItem('careeros_auth_token');
                window.dispatchEvent(new CustomEvent('careeros-locked'));
              }}>
                <LockKeyhole size={16} aria-hidden /> Lock
              </button>
            )}
          </div>
          {loading && !profile && (
            <div className="loading" role="status">
              Loading your workspace…
            </div>
          )}
          {error && (
            <div className="banner banner-error" role="alert">
              <span>{error}</span>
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
              shortlistedJobIds={applications.map((a) => a.job_canonical_id)}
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
      <nav className="mobile-bottom-nav" aria-label="Quick mobile navigation" inert={mobileOpen}>
        {(
          [
            { id: 'briefing', label: 'Today', icon: Sparkles },
            { id: 'feed', label: 'Jobs', icon: Compass },
            { id: 'applications', label: 'Apps', icon: FileCheck2 },
            { id: 'comms', label: 'Inbox', icon: MessageSquareMore },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`bottom-nav-btn ${active ? 'active' : ''}`}
              aria-current={active ? 'page' : undefined}
              onClick={() => switchTab(item.id)}
            >
              <Icon size={18} />
              <span>{item.label}</span>
            </button>
          );
        })}
        <button
          type="button"
          className={`bottom-nav-btn ${['discovery', 'profile', 'settings'].includes(tab) ? 'active' : ''}`}
          aria-expanded={mobileOpen}
          onClick={() => setMobileOpen(true)}
        >
          <Menu size={18} />
          <span>More</span>
        </button>
      </nav>
    </div>
  );
}

export default App;
