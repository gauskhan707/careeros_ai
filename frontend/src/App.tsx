import { useCallback, useEffect, useState } from 'react';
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
  const [tab, setTab] = useState<Tab>('briefing');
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

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [st, prof, jobResp, apps, comms, srcs, audits, brfs] = await Promise.all([
        api.getStatus(),
        api.getProfile(),
        api.listJobs({
          include_demo: includeDemo,
          q: searchQuery || undefined,
          eligibility: eligibilityFilter || undefined,
          geo_tier: geoTierFilter ? Number(geoTierFilter) : undefined,
          work_mode: workModeFilter || undefined,
          sort_by: sortBy,
          limit: 100,
        }),
        api.listApplications(),
        api.listCommunications(),
        api.listSources(),
        api.getAudit(),
        api.getBriefings(),
      ]);
      setStatus(st);
      setProfile(prof);
      setJobs(jobResp.items);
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
  }, [includeDemo, searchQuery, eligibilityFilter, geoTierFilter, workModeFilter, sortBy]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const navItems: Array<{ id: Tab; label: string; icon: typeof Briefcase; count?: number }> = [
    { id: 'briefing', label: 'Daily Briefing', icon: Sparkles },
    { id: 'feed', label: 'Opportunity Feed', icon: Compass, count: jobs.length },
    { id: 'applications', label: 'Applications & Approvals', icon: FileCheck2, count: applications.length },
    { id: 'comms', label: 'Interviews & Comms', icon: MessageSquareMore, count: communications.length },
    { id: 'discovery', label: 'Sources & Discovery', icon: Radar, count: sources.length },
    { id: 'profile', label: 'Career Profile', icon: UserCheck },
    { id: 'settings', label: 'Security & Ops', icon: Settings },
  ];

  return (
    <div className="app-shell">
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
                type="button"
                className={`nav-btn ${tab === item.id ? 'active' : ''}`}
                onClick={() => {
                  setTab(item.id);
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
            <Shield size={15} /> Safe Local Mode
          </div>
          <div>Dry-run default: {status?.dry_run_default ? 'Enabled' : 'Disabled'}</div>
          <div>
            Live jobs: {status?.counts?.jobs_live ?? 0} · Demo: {status?.counts?.jobs_demo ?? 0}
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <button
              type="button"
              className="btn mobile-menu-btn"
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
              <span className="badge badge-live">Live Profile</span>
            )}
            <span className="badge badge-neutral">IST ({status?.timezone || 'Asia/Kolkata'})</span>
          </div>
        </header>

        <main className="content">
          {error && (
            <div className="banner banner-error" role="alert">
              <span>{error}</span>
              <button type="button" className="btn" onClick={() => void loadAll()}>
                Retry
              </button>
            </div>
          )}

          {tab === 'briefing' && (
            <BriefingView
              status={status}
              profile={profile}
              jobs={jobs}
              applications={applications}
              briefings={briefings}
              onNavigate={(t) => setTab(t)}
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
              loading={loading}
              includeDemo={includeDemo}
              onToggleDemo={setIncludeDemo}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              eligibilityFilter={eligibilityFilter}
              onEligibilityFilterChange={setEligibilityFilter}
              geoTierFilter={geoTierFilter}
              onGeoTierFilterChange={setGeoTierFilter}
              workModeFilter={workModeFilter}
              onWorkModeFilterChange={setWorkModeFilter}
              sortBy={sortBy}
              onSortByChange={setSortBy}
              onRefresh={loadAll}
              onShortlisted={loadAll}
            />
          )}

          {tab === 'applications' && <ApplicationsView applications={applications} onRefresh={loadAll} />}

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

          {tab === 'settings' && <SystemSettings status={status} auditEvents={auditEvents} />}
        </main>
      </div>
    </div>
  );
}

export default App;
