import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { api } from '../api';
import { InterviewsCommsView } from './InterviewsCommsView';

it('distinguishes Gmail verification, empty sync and paused Calendar, and cancels disconnect safely', async () => {
  const connection = {
    provider: 'google', account_email: 'test@example.invalid', service: 'gmail',
    status: 'connected', sync_paused: false, has_access_token: true, has_refresh_token: true,
    token_expires_at: null, history_id: '', error_message: '', scopes: [],
    last_verified_at: '2026-12-19T10:00:00Z', last_renewed_at: '2026-12-19T10:00:00Z',
    last_synced_at: '2026-12-19T09:45:00Z', last_sync_counts: { fetched: 25, ingested: 0, deduped: 0 },
  };
  vi.spyOn(api, 'getGoogleOAuthStatus').mockResolvedValue({
    google_client_configured: true, web_client_required: false, redirect_uri: '', scope_options: {},
    connections: [
      { ...connection, id: 1, scope_mode: 'gmail_metadata' },
      { ...connection, id: 2, scope_mode: 'gmail_readonly' },
      { ...connection, id: 3, scope_mode: 'calendar_readonly', service: 'calendar',
        status: 'paused', sync_paused: true },
    ],
  });
  const revoke = vi.spyOn(api, 'revokeGoogleOAuth').mockResolvedValue({});
  const { unmount } = render(<InterviewsCommsView applications={[]} communications={[]}
    onRefresh={async () => {}} />);
  try {
    expect(await screen.findByText(/same inbox is connected twice/i)).toBeVisible();
    expect(screen.getAllByText(/Access verified/)).toHaveLength(2);
    expect(screen.getAllByText(/25 checked · 0 saved/)).toHaveLength(2);
    expect(screen.getByText('Paused')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Sync Calendar' })).toBeNull();
    fireEvent.click(screen.getAllByRole('button', { name: 'Disconnect' })[0]);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    expect(revoke).not.toHaveBeenCalled();
  } finally {
    unmount();
    vi.restoreAllMocks();
  }
});

it('shows the server callback and hides desktop credentials in production', async () => {
  const redirect = 'https://work.example.org/api/integrations/google/callback';
  vi.spyOn(api, 'getGoogleOAuthStatus').mockResolvedValue({
    google_client_configured: false, web_client_required: true, redirect_uri: redirect,
    scope_options: {}, connections: [],
  });
  const { unmount } = render(<InterviewsCommsView applications={[]} communications={[]}
    onRefresh={async () => {}} />);
  try {
    expect(await screen.findByText(redirect)).toBeVisible();
    expect(screen.queryByLabelText('Choose Google Desktop client JSON')).toBeNull();
  } finally {
    unmount();
    vi.restoreAllMocks();
  }
});
