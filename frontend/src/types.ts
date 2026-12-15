export interface SkillEvidenceItem {
  id?: number;
  category: 'employment' | 'internship' | 'project' | 'education' | 'certification' | 'skill';
  title: string;
  organization: string;
  location: string;
  start_date: string;
  end_date: string;
  is_current: boolean;
  duration_months: number;
  description: string;
  skills: string[];
  evidence_url: string;
  verified_by_user: boolean;
}

export interface GeoTierConfig {
  tier: number;
  key: string;
  label: string;
  enabled: boolean;
}

export interface PreferencesData {
  id: number;
  profile_id: number;
  target_roles: string[];
  role_synonyms: string[];
  experience_min_years: number;
  experience_max_years: number;
  include_stretch_roles: boolean;
  employment_types: string[];
  work_modes: string[];
  geo_priority_tiers: GeoTierConfig[];
  mumbai_radius_km: number;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  weights: Record<string, number>;
  cron_discovery: string;
  cron_briefing: string;
  timezone: string;
  scheduler_enabled: boolean;
  notifications_enabled: boolean;
  missed_run_policy: 'run_once_on_startup' | 'skip_until_next_window';
  dry_run_default: boolean;
}

export interface ResumeVersion {
  id: number;
  version_number: number;
  label: string;
  is_master: boolean;
  original_filename: string;
  file_hash_sha256: string;
  status: string;
  parsed_facts: Record<string, unknown>;
  created_at: string;
}

export interface ProfileData {
  id: number;
  version: number;
  full_name: string;
  email: string;
  phone: string;
  headline: string;
  summary: string;
  city: string;
  state: string;
  country: string;
  authorized_countries: string[];
  needs_sponsorship: boolean;
  visa_notes: string;
  notice_period_days: number | null;
  available_from: string;
  links: Record<string, string>;
  experience_months_verified: number;
  source_mode: 'live' | 'sample_fixture';
  confirmed_by_user_at: string | null;
  preferences: PreferencesData;
  skill_evidence: SkillEvidenceItem[];
  resumes: ResumeVersion[];
}

export interface JobSourceCitation {
  source_name: string;
  source_url: string;
  apply_url: string;
  attribution_text: string;
  verified_at: string | null;
}

export interface EligibilityData {
  status: 'eligible' | 'potentially_eligible' | 'unknown' | 'ineligible';
  is_stretch_role: boolean;
  mandatory_checks: Array<{
    constraint: string;
    outcome: string;
    strictness: string;
    evidence_quote: string;
    source_url?: string;
    timestamp?: string;
  }>;
  missing_requirements: string[];
  uncertain_fields: string[];
}

export interface MatchData {
  score_version: string;
  overall_score: number;
  skills_score: number;
  experience_score: number;
  location_score: number;
  portfolio_score: number;
  alignment_score: number;
  matched_skills: string[];
  skill_gaps: string[];
  evidence_citations: Array<{ claim: string; source: string }>;
  salary_uncertainty_note: string;
  learning_recommendations: string[];
  interview_topics: string[];
  next_action: string;
}

export interface JobItem {
  id: number;
  employer_name: string;
  canonical_title: string;
  normalized_role_family: string;
  requisition_id: string;
  canonical_url: string;
  official_apply_url: string;
  location_raw: string;
  city: string;
  country: string;
  geo_tier: number;
  work_mode: string;
  remote_scope: string;
  remote_restrictions_text: string;
  employment_type: string;
  experience_min_years: number | null;
  experience_max_years: number | null;
  experience_strict: boolean;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  salary_known: boolean;
  required_skills: string[];
  preferred_skills: string[];
  description_sanitized: string;
  injection_flags: string[];
  verification_status: string;
  posted_at: string | null;
  verified_at: string | null;
  is_demo: boolean;
  sources: JobSourceCitation[];
  eligibility: EligibilityData | null;
  match: MatchData | null;
}

export interface SystemStatus {
  status: string;
  version: string;
  environment: string;
  database_dialect: string;
  dry_run_default: boolean;
  scheduler_enabled: boolean;
  timezone: string;
  monthly_budget_usd: number;
  capabilities: Record<string, boolean>;
  active_profile_id: number | null;
  active_profile_mode: string | null;
  counts: Record<string, number>;
}
