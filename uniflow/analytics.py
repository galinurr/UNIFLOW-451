"""Administrator-only document analytics."""
import csv
import io
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from flask import Blueprint, abort, g, make_response, render_template, request, url_for
from sqlalchemy import exists, func

from ai.schema import TYPE_LABELS
from l10n import N_, _

from .auth import login_required_page
from .extensions import db
from .i18n_text import tr
from .models import (Department, Document, DocumentClassification, DocumentStatus, Request,
                     RequestAttachment, RequestStatus, RequestStatusChange, UserRole)

bp = Blueprint("analytics", __name__)

REQUEST_STATUS_LABELS = {
    RequestStatus.submitted: N_("Submitted"),
    RequestStatus.in_review: N_("In review"),
    RequestStatus.needs_info: N_("Needs information"),
    RequestStatus.approved: N_("Approved"),
    RequestStatus.rejected: N_("Rejected"),
    RequestStatus.withdrawn: N_("Withdrawn"),
}
UNASSIGNED = N_("Unassigned")
OPEN_STATUSES = (RequestStatus.submitted, RequestStatus.in_review, RequestStatus.needs_info)


def _date_arg(name):
    value = (request.args.get(name) or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        abort(400, description=_("Use YYYY-MM-DD for %(name)s.", name=name))


def _reviewed_documents(start, end):
    has_status_update = exists().where(
        RequestStatusChange.request_id == Request.id,
        RequestStatusChange.old_status.isnot(None),
        RequestStatusChange.event != "forwarded",   # forwarding does not change the status
    )
    query = (db.session.query(
        Document.id, Document.uploaded_at, DocumentClassification.doc_type,
        DocumentClassification.created_at.label("processed_at"), Request.status,
        Request.submitted_at, Department.name.label("department"),
    ).join(DocumentClassification, DocumentClassification.document_id == Document.id)
       .join(RequestAttachment, RequestAttachment.source_document_id == Document.id)
       .join(Request, Request.id == RequestAttachment.request_id)
       .outerjoin(Department, Department.id == Request.department_id)
       .filter(Document.status == DocumentStatus.processed,
               Document.reviewed_at.isnot(None), has_status_update))
    if start:
        query = query.filter(DocumentClassification.created_at >= datetime.combine(
            start, time.min, tzinfo=timezone.utc))
    if end:
        query = query.filter(DocumentClassification.created_at < datetime.combine(
            end + timedelta(days=1), time.min, tzinfo=timezone.utc))

    # One uploaded file can be attached to more than one request. Attribute it
    # once, to its most recently submitted request, to avoid duplicate totals.
    records = {}
    for row in query.order_by(Request.submitted_at.desc()).all():
        records.setdefault(row.id, row)
    return list(records.values())


def _chart(counter):
    rows = [{"label": label, "value": value} for label, value in counter.most_common()]
    maximum = max((row["value"] for row in rows), default=0)
    for row in rows:
        row["percent"] = round(row["value"] * 100 / maximum) if maximum else 0
    return rows


def analytics_data(start, end):
    documents = _reviewed_documents(start, end)
    by_type = Counter(TYPE_LABELS.get(row.doc_type, row.doc_type) for row in documents)
    by_department = Counter(row.department or UNASSIGNED for row in documents)
    by_status = Counter(REQUEST_STATUS_LABELS[row.status] for row in documents)

    grouped = Counter()
    daily = bool(start and end and (end - start).days <= 45)
    for row in documents:
        processed_at = row.processed_at
        if daily:
            bucket = processed_at.date().isoformat()
        else:
            bucket = processed_at.strftime("%Y-%m")
        grouped[bucket] += 1
    by_period = [{"label": label, "value": grouped[label]} for label in sorted(grouped)]
    maximum = max((row["value"] for row in by_period), default=0)
    for row in by_period:
        row["percent"] = round(row["value"] * 100 / maximum) if maximum else 0

    durations = [(row.processed_at - row.uploaded_at).total_seconds() / 3600
                 for row in documents if row.processed_at and row.uploaded_at]
    average_hours = round(sum(durations) / len(durations), 1) if durations else None

    backlog_query = (db.session.query(
        Department.name, Request.status, func.count(Request.id))
        .outerjoin(Department, Department.id == Request.department_id)
        .filter(Request.status.in_(OPEN_STATUSES))
        .group_by(Department.name, Request.status))
    backlog = defaultdict(Counter)
    for department, status, count in backlog_query.all():
        backlog[department or UNASSIGNED][REQUEST_STATUS_LABELS[status]] += count
    backlog_rows = []
    for department in sorted(backlog):
        counts = backlog[department]
        backlog_rows.append({
            "label": department,
            "value": sum(counts.values()),
            "submitted": counts["Submitted"],
            "in_review": counts["In review"],
            "needs_info": counts["Needs information"],
        })
    max_backlog = max((row["value"] for row in backlog_rows), default=0)
    for row in backlog_rows:
        row["percent"] = round(row["value"] * 100 / max_backlog) if max_backlog else 0

    return {
        "total": len(documents),
        "average_hours": average_hours,
        "by_type": _chart(by_type),
        "by_department": _chart(by_department),
        "by_status": _chart(by_status),
        "by_period": by_period,
        "backlog": backlog_rows,
    }


def _authorized_admin():
    if g.user.role != UserRole.admin:
        abort(403)


@bp.get("/admin/analytics")
@login_required_page
def dashboard():
    _authorized_admin()
    start, end = _date_arg("from"), _date_arg("to")
    if start and end and start > end:
        abort(400, description=_("“From” must be on or before “to”."))
    data = analytics_data(start, end)
    return make_response(render_template(
        "analytics.html", user=g.user, active="analytics", data=data,
        date_from=start.isoformat() if start else "",
        date_to=end.isoformat() if end else "",
        export_url=url_for(".export_csv", **request.args.to_dict())))


@bp.get("/admin/analytics/export.csv")
@login_required_page
def export_csv():
    _authorized_admin()
    start, end = _date_arg("from"), _date_arg("to")
    if start and end and start > end:
        abort(400, description=_("“From” must be on or before “to”."))
    data = analytics_data(start, end)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([_("Metric"), _("Group"), _("Count"), _("Details")])
    writer.writerow([_("Reviewed processed documents"), _("Total"), data["total"], ""])
    writer.writerow([_("Average processing time (hours)"), _("Overall"), data["average_hours"] or "", ""])
    for section, rows in ((N_("Document type"), data["by_type"]), (N_("Department"), data["by_department"]),
                          (N_("Request status"), data["by_status"]), (N_("Processing period"), data["by_period"])):
        for row in rows:
            writer.writerow([_(section), tr(row["label"]), row["value"], ""])
    for row in data["backlog"]:
        details = (f"submitted={row['submitted']}; in_review={row['in_review']}; "
                   f"needs_info={row['needs_info']}")
        writer.writerow([_("Current backlog"), tr(row["label"]), row["value"], details])
    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="uniflow-document-analytics.csv"'
    return response
