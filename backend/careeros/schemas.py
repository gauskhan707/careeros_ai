"""Pydantic v2 request and response contracts for CareerOS AI."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
import re
import math


class SkillEvidenceIn(BaseModel):
    category: Literal["employment", "internship", "project", "education", "certification", "skill"]
    title: str = Field(min_length=1, max_length=240)
    organization: str = Field(default="", max_length=240)
    location: str = Field(default="", max_length=160)
    start_date: str = Field(default="", max_length=32)
    end_date: str = Field(default="", max_length=32)
    is_current: bool = False
    duration_months: int = Field(default=0, ge=0, le=600)
    description: str = Field(default="", max_length=4000)
    skills: list[str] = Field(default_factory=list)
    evidence_url: str = Field(default="", max_length=500)
    verified_by_user: bool = True


class SkillEvidenceOut(SkillEvidenceIn):
    id: int
    profile_id: int
    resume_version_id: int | None = None
    created_at: datetime


class GeoTierConfig(BaseModel):
    tier: int = Field(ge=1, le=9)
    key: str
    label: str
    enabled: bool = True


class PreferenceUpdateIn(BaseModel):
    target_roles: list[str] | None = None
    related_roles: list[str] | None = None
    role_synonyms: list[str] | None = None
    experience_min_years: float | None = Field(default=None, ge=0.0, le=50.0)
    experience_max_years: float | None = Field(default=None, ge=0.0, le=50.0)
    include_stretch_roles: bool | None = None
    employment_types: list[str] | None = None
    excluded_title_keywords: list[str] | None = None
    work_modes: list[str] | None = None
    geo_priority_tiers: list[GeoTierConfig] | None = None
    search_cities: list[str] | None = Field(default=None, max_length=100)
    paused_search_cities: list[str] | None = Field(default=None, max_length=100)
    city_aliases: dict[str, list[str]] | None = None
    mumbai_radius_km: int | None = Field(default=None, ge=5, le=200)
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, max_length=16)
    salary_period: str | None = Field(default=None, max_length=24)
    scoring_preset: Literal["ds_ml_preset", "legacy_baseline"] | None = None
    weights: dict[str, float] | None = None
    cron_discovery: str | None = None
    cron_briefing: str | None = None
    timezone: str | None = None
    scheduler_enabled: bool | None = None
    notifications_enabled: bool | None = None
    missed_run_policy: Literal["run_once_on_startup", "skip_until_next_window"] | None = None
    dry_run_default: bool | None = None

    @field_validator("cron_discovery", "cron_briefing")
    @classmethod
    def daily_cron(cls, value):
        if value is not None and not re.fullmatch(r"(?:[0-5]?\d) (?:[01]?\d|2[0-3]) \* \* \*", value):
            raise ValueError("Choose a daily time in IST.")
        return value

    @field_validator("search_cities", "paused_search_cities")
    @classmethod
    def valid_search_cities(cls, value):
        if value is None:
            return None
        from careeros.agents.discovery.inventory import MARKET_CITY_PRESETS

        known = {
            f"{city}, {market}"
            for market, preset in MARKET_CITY_PRESETS.items()
            for city in preset["cities"]
        }
        cleaned: list[str] = []
        custom_pat = re.compile(r"^[^,<>{}\[\]\r\n]{2,60},\s*[^,<>{}\[\]\r\n]{2,60}$")
        for item in value:
            raw = str(item or "").strip()
            if raw in known:
                cleaned.append(raw)
                continue
            if not custom_pat.fullmatch(raw):
                raise ValueError("Select or enter cities in 'City, Country' format")
            city_part, country_part = raw.split(",", 1)
            city_norm = " ".join(city_part.split())
            country_norm = " ".join(country_part.split())
            if len(city_norm) < 2 or len(country_norm) < 2:
                raise ValueError("Select or enter cities in 'City, Country' format")
            cleaned.append(f"{city_norm}, {country_norm}")
        return list(dict.fromkeys(cleaned))

    @field_validator("city_aliases")
    @classmethod
    def valid_city_aliases(cls, value):
        if value is None:
            return None
        if len(value) > 50:
            raise ValueError("Too many city alias groups")
        safe_pat = re.compile(r"^[^<>{}\[\]\r\n]{2,60}$")
        out: dict[str, list[str]] = {}
        for k, aliases in value.items():
            key_clean = " ".join(str(k or "").split())
            if not key_clean or len(key_clean) > 80 or any(ch in key_clean for ch in "<>{}[]\r\n"):
                raise ValueError("Invalid canonical city name for alias")
            if not isinstance(aliases, list) or len(aliases) > 10:
                raise ValueError("Aliases must be a list of up to 10 items")
            clean_aliases = []
            for a in aliases:
                val = " ".join(str(a or "").split())
                if val:
                    if not safe_pat.fullmatch(val):
                        raise ValueError("Invalid city alias format")
                    clean_aliases.append(val)
            if clean_aliases:
                out[key_clean] = list(dict.fromkeys(clean_aliases))
        return out

    @field_validator("cron_discovery", "cron_briefing")
    @classmethod
    def daily_only(cls, value):
        if value and not re.fullmatch(r"[0-5]?\d (?:[01]?\d|2[0-3]) \* \* \*", value):
            raise ValueError("Expected a daily minute and hour, e.g. 0 6 * * *")
        return value

    @field_validator("weights")
    @classmethod
    def check_weights(cls, value):
        if value and not set(value).issubset(
            {"skills", "experience", "location", "portfolio", "alignment", "freshness_employer"}
        ):
            raise ValueError("Unknown score dimension")
        if value is not None and (
            not value
            or any(not math.isfinite(x) or x < 0 for x in value.values())
            or not sum(value.values())
        ):
            raise ValueError("Invalid weights")
        return value

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value):
        if value and value != "Asia/Kolkata":
            raise ValueError("Scheduling uses Asia/Kolkata")
        return value


class PreferenceOut(BaseModel):
    id: int
    profile_id: int
    target_roles: list[str]
    related_roles: list[str]
    available_related_roles: list[str]
    role_synonyms: list[str]
    experience_min_years: float
    experience_max_years: float
    include_stretch_roles: bool
    employment_types: list[str]
    excluded_title_keywords: list[str]
    work_modes: list[str]
    geo_priority_tiers: list[GeoTierConfig]
    search_cities: list[str]
    paused_search_cities: list[str] = Field(default_factory=list)
    city_aliases: dict[str, list[str]] = Field(default_factory=dict)
    mumbai_radius_km: int
    salary_min: int | None
    salary_max: int | None
    salary_currency: str
    salary_period: str
    scoring_preset: str
    weights: dict[str, float]
    cron_discovery: str
    cron_briefing: str
    timezone: str
    scheduler_enabled: bool
    notifications_enabled: bool
    missed_run_policy: str
    dry_run_default: bool


class ProfileUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=5000)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    authorized_countries: list[str] | None = None
    needs_sponsorship: bool | None = None
    visa_notes: str | None = Field(default=None, max_length=2000)
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    available_from: str | None = Field(default=None, max_length=64)
    links: dict[str, str] | None = None
    experience_months_verified: int | None = Field(default=None, ge=0, le=600)
    confirm: bool = False
    skill_evidence: list[SkillEvidenceIn] | None = None
    preferences: PreferenceUpdateIn | None = None


class ResumeVersionOut(BaseModel):
    id: int
    profile_id: int
    version_number: int
    label: str
    is_master: bool
    original_filename: str
    file_hash_sha256: str
    mime_type: str
    status: str
    parsed_facts: dict[str, Any]
    confirmed_facts: dict[str, Any]
    created_at: datetime


class ProfileOut(BaseModel):
    id: int
    version: int
    is_active: bool
    full_name: str
    email: str
    phone: str
    headline: str
    summary: str
    city: str
    state: str
    country: str
    authorized_countries: list[str]
    needs_sponsorship: bool
    visa_notes: str
    notice_period_days: int | None
    available_from: str
    links: dict[str, str]
    experience_months_verified: int
    source_mode: str
    confirmed_by_user_at: datetime | None
    created_at: datetime
    updated_at: datetime
    preferences: PreferenceOut
    skill_evidence: list[SkillEvidenceOut]
    resumes: list[ResumeVersionOut]


class ConfirmResumeFactsIn(BaseModel):
    resume_version_id: int
    profile: ProfileUpdateIn
    skill_evidence: list[SkillEvidenceIn]
    preferences: PreferenceUpdateIn | None = None


class SystemStatusOut(BaseModel):
    jobs_only: bool = False
    status: str
    version: str
    environment: str
    database_dialect: str
    dry_run_default: bool
    scheduler_enabled: bool
    timezone: str
    monthly_budget_usd: float
    capabilities: dict[str, bool]
    active_profile_id: int | None
    active_profile_mode: str | None
    counts: dict[str, int]
