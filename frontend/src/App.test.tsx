import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { App } from './App';

describe('CareerOS App dashboard', () => {
  it('renders navigation tabs, briefing metrics, and switches to Career Profile cleanly', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/system/status')) {
        return new Response(
          JSON.stringify({
            status: 'ok',
            version: '0.1.0',
            environment: 'development',
            database_dialect: 'sqlite',
            dry_run_default: true,
            scheduler_enabled: false,
            timezone: 'Asia/Kolkata',
            monthly_budget_usd: 0,
            capabilities: { exa: false },
            active_profile_id: 1,
            active_profile_mode: 'sample_fixture',
            counts: { jobs_demo: 6, jobs_live: 0 },
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/profile')) {
        return new Response(
          JSON.stringify({
            id: 1,
            version: 1,
            full_name: 'Aarav Sharma (Sample Fixture — 6M Scenario)',
            email: 'sample@example.invalid',
            phone: '',
            headline: '',
            summary: '',
            city: 'Navi Mumbai',
            state: 'Maharashtra',
            country: 'India',
            authorized_countries: ['India'],
            needs_sponsorship: true,
            visa_notes: '',
            notice_period_days: 15,
            available_from: '',
            links: {},
            experience_months_verified: 6,
            source_mode: 'sample_fixture',
            confirmed_by_user_at: null,
            preferences: {
              id: 1,
              profile_id: 1,
              target_roles: ['Data Scientist'],
              role_synonyms: [],
              experience_min_years: 0,
              experience_max_years: 2,
              include_stretch_roles: true,
              employment_types: ['full_time'],
              work_modes: ['remote'],
              geo_priority_tiers: [],
              mumbai_radius_km: 45,
              salary_min: 600000,
              salary_max: 1200000,
              salary_currency: 'INR',
              salary_period: 'annual',
              weights: {},
              cron_discovery: '0 6 * * *',
              cron_briefing: '0 8 * * *',
              timezone: 'Asia/Kolkata',
              scheduler_enabled: false,
              notifications_enabled: true,
              missed_run_policy: 'run_once_on_startup',
              dry_run_default: true,
            },
            skill_evidence: [],
            resumes: [],
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/jobs')) {
        return new Response(JSON.stringify({ total: 0, limit: 100, offset: 0, items: [] }), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal('fetch', fetchMock);
    render(<App />);
    expect(screen.getByText(/CareerOS AI/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/Eligible Matches/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Sample 6M Fixture/i)).toBeInTheDocument();
    const primaryNav = screen.getByRole('navigation', { name: 'Primary navigation' });
    expect(primaryNav).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Quick mobile navigation' })).toBeInTheDocument();
    for (const label of ['Today', 'Jobs', 'Applications', 'Inbox & Interviews', 'Job Sources', 'My Profile', 'Settings']) {
      expect(within(primaryNav).getByRole('button', { name: new RegExp(`^${label}`) })).toBeInTheDocument();
    }

    fireEvent.click(screen.getByRole('button', { name: 'My Profile' }));
    await waitFor(() => {
      expect(screen.getByDisplayValue(/Aarav Sharma/i)).toBeInTheDocument();
    });
    vi.unstubAllGlobals();
  });

  it('shows only sign-in before unlock, forgets rejected tokens and locks on demand', async () => {
    const fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (new Headers(init?.headers).get('Authorization') !== 'Bearer test-only') {
        return new Response('{}', { status: 401 });
      }
      if (path.includes('/api/system/status')) return Response.json({ counts: {} });
      if (path.includes('/api/profile')) return new Response('{}', { status: 503 });
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetchMock);
    sessionStorage.clear();
    render(<App />);
    const token = await screen.findByLabelText('Access token');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('navigation')).toBeNull();
    fireEvent.change(token, { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: 'Unlock workspace' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Token rejected');
    expect(sessionStorage.getItem('careeros_auth_token')).toBeNull();
    fireEvent.change(token, { target: { value: ' test-only ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Unlock workspace' }));
    expect(await screen.findByText(/Could not refresh profile/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lock workspace' }));
    expect(screen.queryByRole('navigation')).toBeNull();
    expect(sessionStorage.getItem('careeros_auth_token')).toBeNull();
    vi.unstubAllGlobals();
  });
});
