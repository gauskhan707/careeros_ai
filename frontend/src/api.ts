import type { JobItem, ProfileData, ResumeVersion, SystemStatus } from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = window.localStorage.getItem('careeros_auth_token') || '';
  const headers = new Headers(init?.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    const body = await resp.text();
    let msg = `Request failed (${resp.status})`;
    try {
      const parsed = JSON.parse(body);
      if (parsed?.detail) msg = String(parsed.detail);
    } catch {
      if (body) msg = body;
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  getStatus: () => request<SystemStatus>('/api/system/status'),
  getAudit: () => request<Array<Record<string, unknown>>>('/api/system/audit?limit=40'),
  getProfile: () => request<ProfileData>('/api/profile'),
  updateProfile: (payload: Record<string, unknown>) =>
    request<ProfileData>('/api/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  uploadResume: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<ResumeVersion>('/api/profile/resume/upload', {
      method: 'POST',
      body: form,
    });
  },
  confirmResume: (payload: Record<string, unknown>) =>
    request<ProfileData>('/api/profile/resume/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  seedDemo: () =>
    request<{ profile_id: number; source_mode: string; seeded_demo_jobs: number }>(
      '/api/profile/demo-seed',
      { method: 'POST' },
    ),
  exportProfile: () => request<Record<string, unknown>>('/api/profile/export'),
  deleteProfile: (deleteDemoJobs = false) =>
    request<{ deleted: boolean }>(`/api/profile?delete_demo_jobs=${deleteDemoJobs}`, {
      method: 'DELETE',
    }),
  listJobs: (params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') qs.set(k, String(v));
    });
    return request<{ total: number; items: JobItem[] }>(`/api/jobs?${qs.toString()}`);
  },
  listSources: () => request<Array<Record<string, unknown>>>('/api/discovery/sources'),
  runDiscovery: (sourceKeys?: string[], maxPerSource = 12) =>
    request<{ task_run_id: number; status: string; summary: Record<string, unknown> }>(
      '/api/discovery/run',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source_keys: sourceKeys || null, max_per_source: maxPerSource }),
      },
    ),
  inspectUrl: (payload: Record<string, string>) =>
    request<Record<string, unknown>>('/api/discovery/inspect-url', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
};
