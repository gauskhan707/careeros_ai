"""Reproducible Phase 7 Provider Coverage & Matching Quality Benchmark."""

from __future__ import annotations

import asyncio
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from careeros.agents.discovery.adapters import build_adapter_registry  # noqa: E402
from careeros.agents.discovery.workers import ensure_default_sources  # noqa: E402
from careeros.agents.matching.engine import run_matching_for_active_profile  # noqa: E402
from careeros.config import get_settings  # noqa: E402
from careeros.db.base import Base, get_session_factory, reset_db_engine  # noqa: E402
from careeros.db.models import (  # noqa: E402
    EligibilityAssessment,
    JobCanonical,
    JobSourceEvidence,
    MatchAssessment,
)
from careeros.services.profile_service import (  # noqa: E402
    seed_sample_profile_and_demo_jobs,
    get_or_create_active_profile,
)


async def run_benchmark(active_only=False) -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "benchmark.db"
        settings = get_settings()
        settings.data_dir = Path(tmp) / "data"
        settings.ensure_directories()
        engine = reset_db_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            Base.metadata.create_all(bind=engine)
            return await _run_benchmark_inner(active_only)
        finally:
            engine.dispose()


async def _run_benchmark_inner(active_only) -> dict:
    from collections import Counter, defaultdict
    from careeros.agents.discovery.normalizer import is_target_role
    from careeros.orchestrator.engine import run_discovery_orchestration
    from careeros.db.models import Source, utcnow
    from datetime import timezone

    with get_session_factory()() as db:
        seed_sample_profile_and_demo_jobs(db)
        db.query(JobCanonical).filter_by(is_demo=True).delete()
        db.commit()
        sources = ensure_default_sources(db)
        keys = [
            s.adapter_key
            for s in sources
            if (s.status == "active" or not active_only)
            and not s.requires_credentials
            and s.adapter_key in build_adapter_registry()
            and s.access_method != "disabled_restricted"
        ]
        for s in sources:
            if s.adapter_key in keys:
                s.status = "active"  # isolated benchmark only, never modifies the user's registry
        db.commit()
        start = utcnow()
        run = await run_discovery_orchestration(
            db, source_keys=keys, max_per_source=25, max_requests=10
        )
        summary = run_matching_for_active_profile(db)
        records = (
            db.query(JobCanonical, EligibilityAssessment, MatchAssessment)
            .join(EligibilityAssessment, EligibilityAssessment.job_canonical_id == JobCanonical.id)
            .join(MatchAssessment, MatchAssessment.eligibility_id == EligibilityAssessment.id)
            .all()
        )
        by_source = defaultdict(set)
        for ev, key in db.query(JobSourceEvidence, Source.adapter_key).join(
            Source, Source.id == JobSourceEvidence.source_id
        ):
            by_source[ev.job_canonical_id].add(key)
        stats = run["summary"]["providers"]
        labels = {"eligible": 0, "potentially_eligible": 1, "unknown": 2, "ineligible": 3}

        def age(j):
            return (start - j.posted_at.replace(tzinfo=timezone.utc)).days if j.posted_at else None

        def relevant(j, e):
            # A reproducible screening proxy, independent from the human review below.
            return (
                e.status in {"eligible", "potentially_eligible"}
                and j.normalized_role_family != "other"
                and j.verification_status in {"verified_open", "probably_open"}
                and (age(j) is None or 0 <= age(j) <= 30)
            )

        for stat in stats:
            key = stat["source"]
            rows = [(j, e) for j, e, m in records if key in by_source[j.id]]
            stat.update(
                unique=len(rows),
                relevant=sum(relevant(j, e) for j, e in rows),
                exclusive_relevant=sum(
                    relevant(j, e) and len(by_source[j.id]) == 1 for j, e in rows
                ),
                india=sum(j.geo_tier in {1, 3, 4, 5, 6, 7, 8} for j, e in rows),
                india_remote=sum(
                    j.remote_scope in {"india_remote", "global_remote_india_eligible"}
                    for j, e in rows
                ),
                junior=sum(
                    j.experience_min_years is not None and j.experience_min_years <= 2
                    for j, e in rows
                ),
                verified=sum(j.verification_status == "verified_open" for j, e in rows),
                missing_salary=sum(not j.salary_known for j, e in rows),
                missing_date=sum(not j.posted_at for j, e in rows),
                age_0_7=sum(age(j) is not None and 0 <= age(j) <= 7 for j, e in rows),
                age_8_30=sum(age(j) is not None and 8 <= age(j) <= 30 for j, e in rows),
                tier_relevant=dict(Counter(j.geo_tier for j, e in rows if relevant(j, e))),
            )
        records = [r for r in records if r[0].verification_status not in {"expired", "withdrawn"}]
        records.sort(
            key=lambda r: (
                max(0, labels[r[1].status] - 1),
                r[0].geo_tier,
                labels[r[1].status],
                -r[2].overall_score,
                -r[0].posted_at.replace(tzinfo=timezone.utc).timestamp() if r[0].posted_at else 0,
                r[0].id,
            )
        )
        profile = get_or_create_active_profile(db)
        return {
            "roles": profile.preferences.target_roles_json,
            "active_only": active_only,
            "started_utc": start,
            "finished_utc": utcnow(),
            "cost_usd": 0,
            "provider_stats": stats,
            "blocked": [s.adapter_key for s in sources if s.requires_credentials],
            "relevant": sum(relevant(j, e) for j, e, m in records),
            "by_tier": dict(Counter(j.geo_tier for j, e, m in records if relevant(j, e))),
            "canonical": len(records),
            "evidence": db.query(JobSourceEvidence).count(),
            "verification": dict(Counter(j.verification_status for j, e, m in records)),
            "matching": summary,
            "review": [
                {
                    "id": j.id,
                    "source": sorted(by_source[j.id]),
                    "job": j.canonical_title,
                    "company": j.employer_name,
                    "place": j.location_raw,
                    "tier": j.geo_tier,
                    "eligibility": e.status,
                    "target": is_target_role(
                        j.canonical_title,
                        j.normalized_role_family,
                        profile.preferences.target_roles_json,
                    ),
                    "screened": relevant(j, e),
                    "verification": j.verification_status,
                    "remote": j.remote_scope,
                    "score": m.overall_score,
                    "age": age(j),
                    "min": j.experience_min_years,
                    "url": j.canonical_url,
                    "excerpt": j.description_sanitized[:1400],
                }
                for j, e, m in records
            ],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--active-only", action="store_true", help="Exclude feeds disabled by default"
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run_benchmark(args.active_only)), indent=2, default=str))
