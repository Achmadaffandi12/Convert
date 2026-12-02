import math
import os
from datetime import datetime, timedelta, timezone

from flask import Blueprint, flash, redirect, render_template, request, url_for

from database.db import ConversionHistory, db

history_bp = Blueprint("history", __name__)


@history_bp.route("/history")
def history_list():
    q = request.args.get("q", "").strip()
    period = request.args.get("period", "all")
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = 15

    session = db.session
    query = session.query(ConversionHistory)

    if q:
        like_pat = f"%{q}%"
        query = query.filter(
            (ConversionHistory.bank_name.ilike(like_pat))
            | (ConversionHistory.source_filename.ilike(like_pat))
            | (ConversionHistory.profile_name.ilike(like_pat))
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if period == "today":
        query = query.filter(ConversionHistory.conversion_date >= now.replace(hour=0, minute=0, second=0, microsecond=0))
    elif period == "week":
        query = query.filter(ConversionHistory.conversion_date >= now - timedelta(days=7))
    elif period == "month":
        query = query.filter(ConversionHistory.conversion_date >= now - timedelta(days=30))

    total = query.count()
    total_pages = max(math.ceil(total / per_page), 1)
    page = min(page, total_pages)

    items = (
        query.order_by(ConversionHistory.conversion_date.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    return render_template(
        "history.html",
        items=items,
        q=q,
        period=period,
        page=page,
        total_pages=total_pages,
        total=total,
    )


@history_bp.route("/history/<int:conversion_id>")
def history_detail(conversion_id: int):
    return redirect(url_for("preview.preview_conversion", conversion_id=conversion_id))


@history_bp.route("/history/<int:conversion_id>/delete", methods=["POST"])
def delete_history(conversion_id: int):
    session = db.session
    conv = session.get(ConversionHistory, conversion_id)
    if not conv:
        flash("Riwayat konversi tidak ditemukan.", "danger")
        return redirect(url_for("history.history_list"))

    # Remove exported file if present
    if conv.export_filepath and os.path.exists(conv.export_filepath):
        try:
            os.remove(conv.export_filepath)
        except OSError:
            pass

    session.delete(conv)
    session.commit()
    flash("Riwayat konversi berhasil dihapus.", "success")
    return redirect(url_for("history.history_list"))
