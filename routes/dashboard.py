from datetime import datetime, timedelta, timezone
from flask import Blueprint, jsonify, render_template, request
from sqlalchemy import func, text

from database.db import BankProfile, ConversionHistory, ConversionRow, db

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/health")
def health_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok"}), 200
    except Exception:
        return jsonify({"status": "error"}), 500


def _period_cutoff(period: str):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if period == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        return now - timedelta(days=7)
    if period == "month":
        return now - timedelta(days=30)
    return None


@dashboard_bp.route("/")
def index():
    period = request.args.get("period", "all")
    if period not in ("today", "week", "month", "all"):
        period = "all"

    session = db.session
    cutoff = _period_cutoff(period)

    conv_query = session.query(ConversionHistory)
    if cutoff is not None:
        conv_query = conv_query.filter(ConversionHistory.conversion_date >= cutoff)

    conversions = conv_query.order_by(ConversionHistory.conversion_date.desc()).all()

    total_files = len(conversions)
    total_transactions = sum(c.total_transactions or 0 for c in conversions)
    total_debit = sum(c.debit_count or 0 for c in conversions)
    total_credit = sum(c.credit_count or 0 for c in conversions)
    total_debit_amount = sum(float(c.total_debit_amount or 0) for c in conversions)
    total_credit_amount = sum(float(c.total_credit_amount or 0) for c in conversions)
    review_transactions = sum((c.warning_count or 0) + (c.error_count or 0) for c in conversions)

    total_profiles = session.query(BankProfile).filter(BankProfile.is_active == True).count()  # noqa: E712
    recent_conversions = conversions[:8]

    # Build daily chart series from actual database records (last 14 active days or days in period)
    daily_map: dict[str, dict] = {}
    for c in reversed(conversions):
        day_key = c.conversion_date.strftime("%d/%m/%Y") if c.conversion_date else "Unknown"
        bucket = daily_map.setdefault(day_key, {"files": 0, "transactions": 0, "debit": 0, "credit": 0})
        bucket["files"] += 1
        bucket["transactions"] += c.total_transactions or 0
        bucket["debit"] += c.debit_count or 0
        bucket["credit"] += c.credit_count or 0

    chart_labels = list(daily_map.keys())[-12:]
    chart_transactions = [daily_map[k]["transactions"] for k in chart_labels]
    chart_debit = [daily_map[k]["debit"] for k in chart_labels]
    chart_credit = [daily_map[k]["credit"] for k in chart_labels]

    return render_template(
        "dashboard.html",
        period=period,
        stats={
            "total_files": total_files,
            "total_transactions": total_transactions,
            "total_debit": total_debit,
            "total_credit": total_credit,
            "total_debit_amount": total_debit_amount,
            "total_credit_amount": total_credit_amount,
            "total_profiles": total_profiles,
            "review_transactions": review_transactions,
        },
        recent_conversions=recent_conversions,
        chart_data={
            "labels": chart_labels,
            "transactions": chart_transactions,
            "debit": chart_debit,
            "credit": chart_credit,
        },
    )
