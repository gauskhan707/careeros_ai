import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { api } from '../api';
import type { JobItem } from '../types';
import { OpportunityFeed } from './OpportunityFeed';
import { PublicJobs } from './PublicJobs';

const makeJob = (overrides: Partial<JobItem>): JobItem => ({
  id: 1,
  canonical_title: 'Junior ML Engineer',
  normalized_role_family: 'ml_engineer',
  requisition_id: 'REQ-1',
  employer_name: 'Alpha Labs',
  canonical_url: 'https://jobs.example.invalid/1',
  official_apply_url: 'https://jobs.example.invalid/1/apply',
  location_raw: 'Mumbai, India',
  city: 'Mumbai',
  country: 'India',
  geo_tier: 3,
  work_mode: 'hybrid',
  remote_scope: 'india_only',
  remote_restrictions_text: '',
  employment_type: 'full_time',
  experience_min_years: 0,
  experience_max_years: 2,
  experience_strict: false,
  salary_min: null,
  salary_max: null,
  salary_currency: 'INR',
  salary_period: 'annual',
  salary_known: false,
  required_skills: ['Python'],
  preferred_skills: [],
  description_sanitized: 'ML role in Mumbai.',
  injection_flags: [],
  posted_at: '2026-12-19T00:00:00Z',
  verified_at: '2026-12-19T00:00:00Z',
  verification_status: 'verified_open',
  is_demo: false,
  sources: [],
  eligibility: null,
  match: null,
  ...overrides,
});

it('filters public roles without exposing personal scores or mislabeling unverified jobs', async () => {
  vi.spyOn(api, 'listSources').mockResolvedValue([]);
  const query = vi.spyOn(api, 'listJobs').mockResolvedValue({
    items: [makeJob({ verification_status: 'probably_open', verified_at: null, work_mode: 'remote',
      remote_scope: 'unknown', official_apply_url: 'javascript:alert(1)' })],
    total: 1, offset: 0, limit: 12,
  });
  const { unmount } = render(<PublicJobs />);
  try {
    expect(await screen.findByText('Likely open')).toBeVisible();
    expect(screen.getByText(/Check India eligibility/)).toBeVisible();
    expect(screen.queryByRole('link', { name: /View opening/ })).toBeNull();
    expect(screen.queryByText('Verified open')).toBeNull();
    expect(query).toHaveBeenCalledWith(expect.objectContaining({
      target_only: true, include_demo: false, employment_type: 'full_time', junior_only: true,
    }));
    fireEvent.change(screen.getByLabelText('Location'), {target:{value:'3'}});
    await waitFor(() => expect(query).toHaveBeenCalledWith(expect.objectContaining({geo_tier:'3'})));
  } finally {
    unmount();
    vi.restoreAllMocks();
  }
});

it('distinguishes a relocation mention from a visa offer on the public board', async () => {
  vi.spyOn(api, 'listSources').mockResolvedValue([]);
  vi.spyOn(api, 'listJobs').mockResolvedValue({
    items: [makeJob({ geo_tier: 9, location_raw: 'London, UK',
      legal_eligibility: { relocation: {status: 'confirmed'}, visa_sponsorship: {status: 'unknown'} } })],
    total: 1, offset: 0, limit: 12,
  });
  const { unmount } = render(<PublicJobs />);
  try {
    expect(await screen.findByText(/Relocation mentioned · Check visa requirements/)).toBeVisible();
    expect(screen.queryByText(/Sponsorship mentioned/)).toBeNull();
    expect(screen.getByRole('link', { name: /View opening for Junior ML Engineer/ }))
      .toHaveAttribute('href', 'https://jobs.example.invalid/1/apply');
  } finally {
    unmount();
    vi.restoreAllMocks();
  }
});

const sampleJobs: JobItem[] = [
  makeJob({ id: 11 }),
  makeJob({
    id: 12,
    canonical_title: 'Graduate Data Scientist',
    normalized_role_family: 'data_scientist',
    employer_name: 'Beta AI',
    location_raw: 'Remote, India',
    city: '',
    geo_tier: 1,
    work_mode: 'remote',
  }),
];

describe('OpportunityFeed batch workflow', () => {
  it('supports Select Page and batch thumbs up / dismiss signals with single matching refresh', async () => {
    const sendFeedback = vi.spyOn(api, 'sendFeedback').mockResolvedValue({});
    const runMatching = vi.spyOn(api, 'runMatching').mockResolvedValue({});
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const onShortlisted = vi.fn().mockResolvedValue(undefined);

    render(
      <OpportunityFeed
        jobs={sampleJobs}
        page={0}
        total={2}
        setPage={vi.fn()}
        filters={{}}
        setFilters={vi.fn()}
        loading={false}
        includeDemo={false}
        onToggleDemo={vi.fn()}
        searchQuery=""
        onSearchChange={vi.fn()}
        eligibilityFilter=""
        onEligibilityFilterChange={vi.fn()}
        geoTierFilter=""
        onGeoTierFilterChange={vi.fn()}
        workModeFilter=""
        onWorkModeFilterChange={vi.fn()}
        sortBy="geo_priority"
        onSortByChange={vi.fn()}
        onRefresh={onRefresh}
        onShortlisted={onShortlisted}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Select Page (2)' }));
    fireEvent.click(screen.getByRole('button', { name: /Like Selected \(2\)/i }));

    await waitFor(() => {
      expect(sendFeedback).toHaveBeenCalledTimes(2);
      expect(runMatching).toHaveBeenCalledTimes(1);
      expect(onRefresh).toHaveBeenCalledTimes(1);
    });
    expect(sendFeedback).toHaveBeenNthCalledWith(1, 11, 'thumbs_up');
    expect(sendFeedback).toHaveBeenNthCalledWith(2, 12, 'thumbs_up');

    fireEvent.click(screen.getByLabelText('Select Graduate Data Scientist'));
    fireEvent.click(screen.getByRole('button', { name: /Hide Selected \(1\)/i }));
    await waitFor(() => {
      expect(sendFeedback).toHaveBeenCalledWith(12, 'dismiss');
      expect(runMatching).toHaveBeenCalledTimes(2);
    });

    vi.restoreAllMocks();
  });

  it('supports quick filter chips, Filters drawer toggle, and Already Saved indicator', () => {
    const onEligibilityFilterChange = vi.fn();
    render(
      <OpportunityFeed
        jobs={sampleJobs}
        page={0}
        total={2}
        setPage={vi.fn()}
        filters={{}}
        setFilters={vi.fn()}
        loading={false}
        includeDemo={false}
        onToggleDemo={vi.fn()}
        searchQuery=""
        onSearchChange={vi.fn()}
        eligibilityFilter=""
        onEligibilityFilterChange={onEligibilityFilterChange}
        geoTierFilter=""
        onGeoTierFilterChange={vi.fn()}
        workModeFilter=""
        onWorkModeFilterChange={vi.fn()}
        sortBy="geo_priority"
        onSortByChange={vi.fn()}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShortlisted={vi.fn().mockResolvedValue(undefined)}
        shortlistedJobIds={[11]}
      />,
    );

    expect(screen.getByText('Saved')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Eligible Only' }));
    expect(onEligibilityFilterChange).toHaveBeenCalledWith('eligible');

    const filtersBtn = screen.getByRole('button', { name: /Filters/i });
    const wasExpanded = filtersBtn.getAttribute('aria-expanded') === 'true';
    fireEvent.click(filtersBtn);
    expect(filtersBtn).toHaveAttribute('aria-expanded', String(!wasExpanded));
  });
});
