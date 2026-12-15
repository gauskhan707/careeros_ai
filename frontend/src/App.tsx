import { useCallback, useEffect, useState } from 'react';
import { Briefcase, Compass, Menu, Radar, Settings, Shield, UserCheck, X } from 'lucide-react';
import { api } from './api';
import { DiscoverySources } from './components/DiscoverySources';
import { OpportunityFeed } from './components/OpportunityFeed';
import { ProfileOnboarding } from './components/ProfileOnboarding';
import { SystemSettings } from './components/SystemSettings';
import type { JobItem, ProfileData, SystemStatus } from './types';

type Tab = 'feed' | 'discovery' | 'profile' | 'settings';

export function App() {
  const [tab, setTab] = useState<Tab>('profile');
  const [mobileOpen, setMobileOpen] = useState(false);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [sources, setSources] = useState<Array<Record<string, unknown>>>([]);
  const [auditEvents, setAuditEvents] = useState<Array<Record<string, unknown>>>([]);
  const [includeDemo, setIncludeDemo] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [st, prof, jobResp, srcs, audits] = await Promise.all([
        api.getStatus(),
        api.getProfile(),
        api.listJobs({ include_demo: includeDemo, q: searchQuery || undefined }),
        api.listSources(),
        api.getAudit(),
      ]);
      setStatus(st);
      setProfile(prof);
      setJobs(jobResp.items);
      setSources(srcs);
      setAuditEvents(audits);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to connect to CareerOS API');
    } finally {
      setLoading(false);
    }
  }, [includeDemo, searchQuery]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const navItems: Array<{ id: Tab; label: string; icon: typeof Briefcase }> = [
    { id: 'feed', label: 'Opportunity Feed', icon: Compass },
    { id: 'discovery', label: 'Sources & Discovery', icon: Radar },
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
                <Icon size={18} />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
            <Shield size={15} /> Safe Local Mode
          </div>
          <div>Dry-run default: {status?.dry_run_default ? 'Enabled' : 'Disabled'}</div>
          <div>Demo jobs: {status?.counts?.jobs_demo ?? 0} · Live: {status?.counts?.jobs_live ?? 0}</div>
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
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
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

          {tab === 'profile' && profile && (
            <ProfileOnboarding profile={profile} onUpdated={setProfile} onReloadAll={loadAll} />
          )}

          {tab === 'feed' && (
            <OpportunityFeed
              jobs={jobs}
              loading={loading}
              includeDemo={includeDemo}
              onToggleDemo={setIncludeDemo}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              onRefresh={loadAll}
            />
          )}

          {tab === 'discovery' && <DiscoverySources sources={sources} onDiscoveryCompleted={loadAll} />}

          {tab === 'settings' && <SystemSettings status={status} auditEvents={auditEvents} />}
        </main>
      </div>
    </div>
  );
}

export default App;
