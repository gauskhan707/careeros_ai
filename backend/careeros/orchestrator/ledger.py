"""Shared atomic request, free-credit, and USD budget accounting ledger."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import case, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import Budget, RequestLog, utcnow

IST = ZoneInfo("Asia/Kolkata")


def _next_day_reset_ist(now_ist: datetime) -> datetime:
    nxt = (now_ist + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.astimezone(timezone.utc)


def _next_month_reset_ist(now_ist: datetime) -> datetime:
    year = now_ist.year + (1 if now_ist.month == 12 else 0)
    month = 1 if now_ist.month == 12 else now_ist.month + 1
    nxt = now_ist.replace(year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0)
    return nxt.astimezone(timezone.utc)


def _open_budget(db: Session, **values: Any) -> Budget:
    """Concurrent first previews must share one counter without resetting any usage."""
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    db.execute(
        insert(Budget).values(**values).on_conflict_do_nothing(index_elements=["period_key", "scope"])
    )
    return db.query(Budget).filter_by(period_key=values["period_key"], scope=values["scope"]).one()


def ensure_ledger_scopes(
    db: Session,
    *,
    provider: str | None = None,
    unit_kind: str = "usd",
    currency: str = "USD",
    provider_call_limit: int = 1000,
    provider_usd_limit: float | None = None,
) -> dict[str, Budget]:
    """Ensure global daily, global monthly, and optional provider-specific budget rows exist."""
    settings = get_settings()
    now_ist = datetime.now(IST)
    month_key = now_ist.strftime("%Y-%m")
    day_key = now_ist.strftime("%Y-%m-%d")

    monthly = (
        db.query(Budget)
        .filter(Budget.period_key == month_key, Budget.scope == "global_monthly")
        .first()
    )
    if monthly is None:
        monthly = _open_budget(
            db,
            period_key=month_key,
            scope="global_monthly",
            limit_usd=settings.careeros_max_monthly_usd_budget,
            spent_usd=0.0,
            limit_calls=10000,
            used_calls=0,
            currency="USD",
            unit_kind="mixed",
            resets_at=_next_month_reset_ist(now_ist),
        )
    else:
        monthly.limit_usd = settings.careeros_max_monthly_usd_budget
        if monthly.resets_at is None:
            monthly.resets_at = _next_month_reset_ist(now_ist)

    daily = (
        db.query(Budget)
        .filter(Budget.period_key == day_key, Budget.scope == "daily_provider_calls")
        .first()
    )
    if daily is None:
        daily = _open_budget(
            db,
            period_key=day_key,
            scope="daily_provider_calls",
            limit_usd=settings.careeros_max_monthly_usd_budget,
            spent_usd=0.0,
            limit_calls=settings.careeros_max_daily_provider_calls,
            used_calls=0,
            currency="REQ",
            unit_kind="requests",
            resets_at=_next_day_reset_ist(now_ist),
        )
    else:
        daily.limit_calls = settings.careeros_max_daily_provider_calls
        daily.limit_usd = settings.careeros_max_monthly_usd_budget
        if daily.resets_at is None:
            daily.resets_at = _next_day_reset_ist(now_ist)

    scopes: dict[str, Budget] = {"global_monthly": monthly, "daily_provider_calls": daily}
    if provider:
        scope_key = f"provider:{provider.lower()}"
        p_row = (
            db.query(Budget)
            .filter(Budget.period_key == month_key, Budget.scope == scope_key)
            .first()
        )
        usd_cap = (
            provider_usd_limit
            if provider_usd_limit is not None
            else (0.0 if unit_kind == "free_credits" else settings.careeros_max_monthly_usd_budget)
        )
        if p_row is None:
            p_row = _open_budget(
                db,
                period_key=month_key,
                scope=scope_key,
                limit_usd=usd_cap,
                spent_usd=0.0,
                limit_calls=provider_call_limit,
                used_calls=0,
                currency=currency,
                unit_kind=unit_kind,
                resets_at=_next_month_reset_ist(now_ist),
            )
        else:
            p_row.limit_calls = provider_call_limit
            p_row.limit_usd = usd_cap
            p_row.currency = currency
            p_row.unit_kind = unit_kind
            if p_row.resets_at is None:
                p_row.resets_at = _next_month_reset_ist(now_ist)
        scopes[scope_key] = p_row

    db.commit()
    return scopes


@dataclass
class BudgetReservation:
    ok: bool
    reason: str
    month_key: str
    day_key: str
    provider_scope: str
    planned_requests: int
    unit_cost_usd: float
    credits_per_request: float
    reserved_usd: float
    reserved_credits: float
    include_global_usd: bool


def reserve_batch_budget(
    db: Session,
    *,
    provider: str,
    planned_requests: int,
    unit_cost_usd: float,
    credits_per_request: float = 0.0,
    unit_kind: str = "usd",
    currency: str = "USD",
    provider_call_limit: int = 1000,
    per_run_cap: int | None = None,
) -> BudgetReservation:
    """Atomically reserve global USD, daily global requests, and per-provider quota/credits."""
    now_ist = datetime.now(IST)
    month_key = now_ist.strftime("%Y-%m")
    day_key = now_ist.strftime("%Y-%m-%d")
    provider_scope = f"provider:{provider.lower()}"

    if per_run_cap is not None and planned_requests > per_run_cap:
        return BudgetReservation(
            ok=False,
            reason=f"Requested {planned_requests} queries exceeds per-run cap of {per_run_cap}.",
            month_key=month_key,
            day_key=day_key,
            provider_scope=provider_scope,
            planned_requests=planned_requests,
            unit_cost_usd=unit_cost_usd,
            credits_per_request=credits_per_request,
            reserved_usd=0.0,
            reserved_credits=0.0,
            include_global_usd=False,
        )

    scopes = ensure_ledger_scopes(
        db,
        provider=provider,
        unit_kind=unit_kind,
        currency=currency,
        provider_call_limit=provider_call_limit,
    )
    monthly = scopes["global_monthly"]
    daily = scopes["daily_provider_calls"]
    p_row = scopes[provider_scope]

    reserved_usd = round(max(0.0, unit_cost_usd) * planned_requests, 8)
    reserved_calls = max(0, int(round(max(0.0, credits_per_request or 1.0) * planned_requests)))

    # Non-billable / free-credit checks do not share quota between providers.
    res_monthly = db.execute(
        update(Budget)
        .where(
            Budget.id == monthly.id,
            Budget.used_calls + planned_requests <= Budget.limit_calls,
            Budget.spent_usd + reserved_usd <= Budget.limit_usd + 1e-12,
        )
        .values(
            spent_usd=Budget.spent_usd + reserved_usd,
            used_calls=Budget.used_calls + planned_requests,
        )
    )
    res_daily = db.execute(
        update(Budget)
        .where(
            Budget.id == daily.id,
            Budget.used_calls + planned_requests <= Budget.limit_calls,
        )
        .values(used_calls=Budget.used_calls + planned_requests)
    )
    provider_conds = [
        Budget.id == p_row.id,
        Budget.used_calls + reserved_calls <= Budget.limit_calls,
    ]
    if reserved_usd > 0:
        provider_conds.append(Budget.spent_usd + reserved_usd <= Budget.limit_usd + 1e-12)
    res_provider = db.execute(
        update(Budget)
        .where(*provider_conds)
        .values(
            spent_usd=Budget.spent_usd + reserved_usd,
            used_calls=Budget.used_calls + reserved_calls,
        )
    )

    if res_monthly.rowcount != 1 or res_daily.rowcount != 1 or res_provider.rowcount != 1:
        db.rollback()
        return BudgetReservation(
            ok=False,
            reason=f"Insufficient budget or request cap remaining for {provider} ({planned_requests} planned).",
            month_key=month_key,
            day_key=day_key,
            provider_scope=provider_scope,
            planned_requests=planned_requests,
            unit_cost_usd=unit_cost_usd,
            credits_per_request=credits_per_request,
            reserved_usd=0.0,
            reserved_credits=0.0,
            include_global_usd=reserved_usd > 0,
        )

    db.commit()
    return BudgetReservation(
        ok=True,
        reason="reserved",
        month_key=month_key,
        day_key=day_key,
        provider_scope=provider_scope,
        planned_requests=planned_requests,
        unit_cost_usd=unit_cost_usd,
        credits_per_request=credits_per_request,
        reserved_usd=reserved_usd,
        reserved_credits=float(reserved_calls),
        include_global_usd=reserved_usd > 0,
    )


def record_request_attempt(
    db: Session,
    *,
    provider: str,
    status: str = "attempted",
    cost_usd: float = 0.0,
    credits_used: float = 0.0,
    workflow_scope: str = "all",
    task_run_id: int | None = None,
) -> RequestLog:
    row = RequestLog(
        provider=provider.lower(),
        requested_at=utcnow(),
        status=status,
        cost_usd=round(max(0.0, cost_usd), 8),
        credits_used=round(max(0.0, credits_used), 4),
        workflow_scope=workflow_scope,
        task_run_id=task_run_id,
    )
    db.add(row)
    return row


def settle_batch_budget(
    db: Session,
    *,
    reservation: BudgetReservation,
    attempted_count: int,
    uncertain_count: int = 0,
) -> dict[str, Any]:
    """Settle actual attempted + uncertain charges and release provably unattempted units."""
    kept_calls = min(reservation.planned_requests, max(0, attempted_count + uncertain_count))
    released_reqs = max(0, reservation.planned_requests - kept_calls)
    released_usd = round(released_reqs * max(0.0, reservation.unit_cost_usd), 8)
    credits_unit = reservation.credits_per_request or 1.0
    released_provider_units = int(round(released_reqs * max(0.0, credits_unit)))

    if released_reqs > 0:
        # Scalar max(a, b) is SQLite-only. CASE works on both managed Postgres and SQLite.
        def remaining(column: Any, amount: float) -> Any:
            return case((column < amount, 0), else_=column - amount)

        db.execute(
            update(Budget)
            .where(
                Budget.period_key == reservation.month_key,
                Budget.scope == "global_monthly",
            )
            .values(
                spent_usd=remaining(Budget.spent_usd, released_usd),
                used_calls=remaining(Budget.used_calls, released_reqs),
            )
        )
        db.execute(
            update(Budget)
            .where(
                Budget.period_key == reservation.day_key,
                Budget.scope == "daily_provider_calls",
            )
            .values(used_calls=remaining(Budget.used_calls, released_reqs))
        )
        db.execute(
            update(Budget)
            .where(
                Budget.period_key == reservation.month_key,
                Budget.scope == reservation.provider_scope,
            )
            .values(
                spent_usd=remaining(Budget.spent_usd, released_usd),
                used_calls=remaining(Budget.used_calls, released_provider_units),
            )
        )
        db.commit()

    return {
        "planned_requests": reservation.planned_requests,
        "attempted_count": attempted_count,
        "uncertain_held_count": uncertain_count,
        "released_requests": released_reqs,
        "charged_usd": round(kept_calls * max(0.0, reservation.unit_cost_usd), 8),
        "held_uncertain_usd": round(uncertain_count * max(0.0, reservation.unit_cost_usd), 8),
        "released_usd": released_usd,
        "charged_credits": round(kept_calls * reservation.credits_per_request, 4)
        if reservation.credits_per_request
        else 0.0,
        "released_credits": round(released_reqs * reservation.credits_per_request, 4)
        if reservation.credits_per_request
        else 0.0,
    }


def get_budget_snapshot(db: Session) -> dict[str, Any]:
    scopes = ensure_ledger_scopes(db)
    now_ist = datetime.now(IST)
    month_key = now_ist.strftime("%Y-%m")
    all_month = (
        db.query(Budget)
        .filter(Budget.period_key == month_key)
        .order_by(Budget.scope.asc())
        .all()
    )
    monthly = scopes["global_monthly"]
    daily = scopes["daily_provider_calls"]
    return {
        "month_key": month_key,
        "daily_key": daily.period_key,
        "monthly_usd_limit": monthly.limit_usd,
        "monthly_usd_spent": round(monthly.spent_usd, 6),
        "daily_request_limit": daily.limit_calls,
        "daily_requests_used": daily.used_calls,
        "daily_resets_at": daily.resets_at.isoformat() if daily.resets_at else None,
        "monthly_resets_at": monthly.resets_at.isoformat() if monthly.resets_at else None,
        "providers": [
            {
                "scope": b.scope,
                "unit_kind": b.unit_kind,
                "currency": b.currency,
                "used_calls": b.used_calls,
                "limit_calls": b.limit_calls,
                "spent_usd": round(b.spent_usd, 6),
                "limit_usd": b.limit_usd,
                "resets_at": b.resets_at.isoformat() if b.resets_at else None,
            }
            for b in all_month
            if b.scope.startswith("provider:")
        ],
    }
