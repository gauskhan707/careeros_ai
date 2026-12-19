import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { api } from '../api';
import type { ProfileData } from '../types';
import { ProfileOnboarding } from './ProfileOnboarding';

const baseProfile: ProfileData = {
  id: 1,
  version: 1,
  full_name: 'Audit Candidate',
  email: 'audit@example.invalid',
  phone: '',
  headline: '',
  summary: '',
  city: 'Mumbai',
  state: 'Maharashtra',
  country: 'India',
  authorized_countries: ['India'],
  needs_sponsorship: true,
  visa_notes: '',
  notice_period_days: 15,
  available_from: '',
  links: {},
  experience_months_verified: 6,
  source_mode: 'live',
  confirmed_by_user_at: null,
  preferences: {
    id: 1,
    profile_id: 1,
    target_roles: ['Data Scientist', 'ML Engineer'],
    related_roles: [],
    available_related_roles: ['Applied Scientist'],
    role_synonyms: [],
    experience_min_years: 0,
    experience_max_years: 2,
    include_stretch_roles: true,
    employment_types: ['full_time'],
    excluded_title_keywords: ['analyst'],
    work_modes: ['remote'],
    geo_priority_tiers: [{ tier: 1, key: 'remote_india', label: 'Remote India', enabled: true }],
    search_cities: [],
    paused_search_cities: [],
    city_aliases: {},
    mumbai_radius_km: 45,
    salary_min: null,
    salary_max: null,
    salary_currency: 'INR',
    salary_period: 'annual',
    scoring_preset: 'ds_ml_preset',
    weights: { skills: 30 },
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
};

describe('ProfileOnboarding editable geography S07', () => {
  it('adds custom city, alias, pauses city, and persists them cleanly', async () => {
    const updateProfile = vi.spyOn(api, 'updateProfile').mockResolvedValue(baseProfile);
    const runMatching = vi.spyOn(api, 'runMatching').mockResolvedValue({});
    const onUpdated = vi.fn();
    const onReloadAll = vi.fn().mockResolvedValue(undefined);

    render(
      <ProfileOnboarding profile={baseProfile} onUpdated={onUpdated} onReloadAll={onReloadAll} />,
    );

    fireEvent.change(screen.getByLabelText('Custom city and country'), {
      target: { value: 'Tokyo, Japan' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add Custom City' }));

    fireEvent.change(screen.getByLabelText('City alias'), {
      target: { value: 'Shibuya' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add Alias' }));

    fireEvent.click(screen.getByRole('button', { name: 'Pause Tokyo, Japan' }));

    fireEvent.click(screen.getByRole('button', { name: /Confirm & Save Profile/i }));
    await waitFor(() => {
      expect(updateProfile).toHaveBeenCalledTimes(1);
    });

    const payload = updateProfile.mock.calls[0][0] as { preferences: Record<string, unknown> };
    expect(payload.preferences.search_cities).toEqual(['Tokyo, Japan']);
    expect(payload.preferences.paused_search_cities).toEqual(['Tokyo, Japan']);
    expect(payload.preferences.city_aliases).toEqual({ 'Tokyo, Japan': ['Shibuya'] });
    expect(runMatching).toHaveBeenCalledTimes(1);

    vi.restoreAllMocks();
  });
});
