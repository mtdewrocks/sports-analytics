"""Monthly user & activity email to ADMIN_NOTIFY_EMAIL.

A background thread checks hourly. The report goes out on the 1st at 8 AM
Central (up to the 7th if the app was down), once per month -- each send is
recorded in monthly_report_log so restarts can't repeat it.
Send one now: POST /api/admin/monthly-report?send=true
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import Column, DateTime, String, func

from app.config import settings
from app.database import Base, SessionLocal
from app.models import Subscription, User
from app.notifications import send_email

logger = logging.getLogger(__name__)
CENTRAL = ZoneInfo("America/Chicago")


class MonthlyReportLog(Base):
    __tablename__ = "monthly_report_log"
    month = Column(String(7), primary_key=True)        # month it was sent in, YYYY-MM
    sent_at = Column(DateTime, default=datetime.utcnow)


def _day(t: Optional[datetime]) -> str:
    """Stored times are naive UTC; show the Central date."""
    if not t:
        return "never"
    return t.replace(tzinfo=timezone.utc).astimezone(CENTRAL).strftime("%b %d, %Y")


def compose(db) -> tuple:
    now = datetime.utcnow()
    cutoff = now - timedelta(days=30)
    users = db.query(User).order_by(User.last_seen_at.desc().nullslast(), User.created_at.desc()).all()
    new = sum(1 for u in users if u.created_at and u.created_at > cutoff)
    active = sum(1 for u in users if u.last_seen_at and u.last_seen_at > cutoff)
    paying = db.query(func.count(func.distinct(Subscription.user_id))).filter(
        Subscription.status == "active").scalar() or 0
    lines = [
        f"Sports Analytics -- user report, {_day(now)}",
        "",
        f"Registered users:       {len(users)}",
        f"New in last 30 days:    {new}",
        f"Active in last 30 days: {active}",
        f"Paying subscribers:     {paying}",
        "",
        "Users (most recently active first):",
    ]
    for u in users:
        name = " ".join(p for p in (u.first_name, u.last_name) if p) or "(no name)"
        lines += ["", f"{name} <{u.email}>" + (f", {u.state}" if u.state else ""),
                  f"  joined {_day(u.created_at)} | last seen {_day(u.last_seen_at)} | "
                  f"last login {_day(u.last_login_at)}"]
    return f"Sports Analytics users: {len(users)} total, {active} active", "\n".join(lines)


def run_once(now: Optional[datetime] = None) -> bool:
    """Send this month's report if it's due. Returns whether it went out."""
    now = (now or datetime.now(timezone.utc)).astimezone(CENTRAL)
    if not settings.ADMIN_NOTIFY_EMAIL or now.day > 7 or (now.day == 1 and now.hour < 8):
        return False
    month = now.strftime("%Y-%m")
    db = SessionLocal()
    try:
        if db.get(MonthlyReportLog, month):
            return False
        if not send_email(settings.ADMIN_NOTIFY_EMAIL, *compose(db)):
            return False                       # retried next hour
        db.add(MonthlyReportLog(month=month))
        db.commit()
        return True
    finally:
        db.close()


def start_background() -> None:
    def loop():
        time.sleep(90)                         # let startup finish first
        while True:
            try:
                run_once()
            except Exception:                  # noqa: BLE001 -- never kill the loop
                logger.exception("monthly report failed")
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name="monthly-report").start()
