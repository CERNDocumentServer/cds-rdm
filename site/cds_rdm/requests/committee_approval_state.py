# -*- coding: utf-8 -*-
#
# This file is part of Invenio.
# Copyright (C) 2026 CERN.
#
# Invenio is free software; you can redistribute it and/or modify it
# under the terms of the GPL-2.0 License; see LICENSE file for more details.

"""Committee Approval state helpers for the record landing page."""

from flask import current_app, g
from invenio_access.permissions import system_identity
from invenio_communities.generators import CommunityRoleNeed
from invenio_i18n import gettext as _
from invenio_rdm_records.requests.record_deletion import current_rdm_records_service
from invenio_requests.proxies import current_requests_service

from cds_rdm.committee_approval_enrollments.utils import (
    get_committee_approval_enrollment,
)


def _get_enrollment(record_ui):
    """Return (community_id, enrollment) if the community is enrolled, else (None, None)."""
    parent = record_ui.get("parent", {}) if record_ui else {}
    default_community_id = parent.get("communities", {}).get("default")
    enrollment = get_committee_approval_enrollment(default_community_id)
    return (default_community_id, enrollment) if enrollment else (None, None)


def _get_parent_committee_approval(record):
    """Read committee_approval dict directly from the parent record object.

    Returns the dict or {} if not set / record not available.
    """
    try:
        return (record._record.parent.get("permission_flags") or {}).get(
            "committee_approval"
        ) or {}
    except Exception:
        return {}


def _get_open_request(record_id, parent_record=None):
    """Return the most-recent committee approval request for the record family.

    Uses parent.get_records_by_parent to build the topic query so we cover
    all versions without a separate DB scan.
    """
    try:
        from invenio_pidstore.models import PersistentIdentifier
        from invenio_rdm_records.records.api import RDMRecord

        if parent_record is not None:
            recids = []
            for rec in RDMRecord.get_records_by_parent(parent_record):
                pid = PersistentIdentifier.query.filter_by(
                    pid_type="recid",
                    object_uuid=str(rec.id),
                    object_type="rec",
                ).first()
                if pid:
                    recids.append(pid.pid_value)
        else:
            recids = [record_id]

        topic_query = " OR ".join(
            f'topic.record:"{r}"' for r in (recids or [record_id])
        )
        results = current_requests_service.search(
            system_identity,
            params={
                "q": (
                    f'({topic_query}) AND type:"committee-approval"'
                    ' AND (status:"submitted" OR status:"declined" OR status:"accepted")'
                ),
                "size": 1,
                "sort": "newest",
            },
        )
        hits = list(results.hits)
        if not hits:
            return None
        req = hits[0]
        status = req.get("status")
        # Status is needed for the workflow timeline for every viewer, but the
        # request link must only be exposed when the current user can read it.
        request_record = current_requests_service.record_cls.get_record(req["id"])
        if not current_requests_service.check_permission(
            g.identity, "read", request=request_record
        ):
            return {"status": status}
        return {
            "id": req["id"],
            "status": status,
            "links": req.get("links", {}),
        }
    except Exception:
        return None


def _check_can_manage_community(community_id):
    """Return True if the current user is a manager or owner of the community."""
    try:
        identity = g.identity
        return any(
            CommunityRoleNeed(community_id, role) in identity.provides
            for role in ("manager", "owner")
        )
    except Exception:
        return False


def _check_can_create_public(can_submit, ea, record_id):
    """Return True if this version may be used as the source for a public record.

    Requires:
    - can_submit is True (user is a manager/owner)
    - an approval number exists on the parent
    - this version's index >= the approved version's index
    - no public record has been created yet
    """
    if not can_submit:
        return False
    if not ea.get("reportnumber"):
        return False
    if ea.get("approved_public_version"):
        return False
    approved_version_recid = ea.get("approved_internal_version")
    if not approved_version_recid or approved_version_recid == record_id:
        return True
    try:
        from invenio_pidstore.models import PersistentIdentifier
        from invenio_rdm_records.records.api import RDMRecord

        appr_pid = PersistentIdentifier.get("recid", approved_version_recid)
        appr_rec = RDMRecord.get_record(appr_pid.object_uuid)
        cur_pid = PersistentIdentifier.get("recid", record_id)
        cur_rec = RDMRecord.get_record(cur_pid.object_uuid)
        return cur_rec.versions.index >= appr_rec.versions.index
    except Exception:
        return True  # fail open — backend will re-validate


def _build_status_only(open_request, approved_report_number, committee_approval):
    """Compact status for non-actors (manage menu + reader sidebar).

    Returns None when approval has not started yet (UI stays hidden).
    """
    request_status = (open_request or {}).get("status")
    report_numbers = approved_report_number or []
    public_recid = (committee_approval or {}).get("approved_public_version")

    if public_recid:
        return {
            "text": None,
            "icon": None,
            "info": None,
            "description": None,
            "public_recid": public_recid,
            "link_text": _("View published record"),
        }
    if report_numbers:
        return {
            "text": _("Accepted"),
            "icon": "check",
            "info": None,
            "description": ", ".join(report_numbers),
            "public_recid": None,
            "link_text": None,
        }
    if request_status == "submitted":
        return {
            "text": _("In progress"),
            "icon": "info",
            "info": _(
                "The request has been submitted and is awaiting committee review."
            ),
            "description": None,
            "public_recid": None,
            "link_text": None,
        }
    if request_status == "declined":
        return {
            "text": _("Declined"),
            "icon": "info",
            "info": _(
                "The request was declined. A community manager or owner can submit again."
            ),
            "description": None,
            "public_recid": None,
            "link_text": None,
        }
    return None


def get_committee_approval_state(record_ui, record=None):
    """Return committee approval state for the record landing page.

    Reads committee_approval from the parent record object (single source of truth).
    No DB scans across versions needed.

    Returns a dict with:
      - can_submit: bool
      - can_create_public: bool
      - approval_label: str
      - committee_name: str or None
      - community_enrolled: bool
      - is_public_approved_record: bool
      - open_request: dict or None — {id, status, links}
      - approved_report_number: list<str> or None
      - approval_date: str or None
      - committee_approval: dict — raw parent committee_approval (for frontend version badges)
      - draft_record_id: str or None
      - status_only: dict or None — text/icon/info/description/public_recid/link_text
    """
    # Read committee_approval from the parent.
    ea = _get_parent_committee_approval(record)
    community_id, enrollment = _get_enrollment(record_ui)

    # Early exit: this IS the public committee-approved copy.
    # The public record's parent has source_internal_version set.
    if ea.get("source_internal_version"):
        # Check if the current identity is allowed to read the original record from which the public one
        # was approved (the PID of the original record is in `source_internal_version`).
        draft_record_id = ea["source_internal_version"]
        draft_record = current_rdm_records_service.record_cls.pid.resolve(
            draft_record_id
        )
        can_view_reviewed_version = current_rdm_records_service.check_permission(
            g.identity, "read", record=draft_record
        )

        return {
            "can_submit": False,
            "can_create_public": False,
            "approval_label": enrollment.label if enrollment else None,
            "committee_name": enrollment.committee_name if enrollment else None,
            "community_enrolled": False,
            "is_public_approved_record": True,
            "open_request": None,
            "approved_report_number": ea.get("reportnumber"),
            "approval_date": None,
            "committee_approval": ea,
            "draft_record_id": draft_record_id,
            "can_view_reviewed_version": can_view_reviewed_version,
            "cern_scientific_community_id": None,
            "status_only": None,
        }

    # Check community enrollment.
    if community_id is None:
        return {
            "can_submit": False,
            "can_create_public": False,
            "approval_label": None,
            "committee_name": None,
            "community_enrolled": False,
            "is_public_approved_record": False,
            "open_request": None,
            "approved_report_number": None,
            "approval_date": None,
            "committee_approval": {},
            "draft_record_id": None,
            "can_view_reviewed_version": False,
            "status_only": None,
        }

    record_id = record_ui.get("id") if record_ui else None

    # Get the parent object for the request search (avoids re-scanning recids).
    parent_record = None
    try:
        parent_record = record._record.parent
    except Exception:
        pass

    open_request = _get_open_request(record_id, parent_record)
    approved_report_number = ea.get("reportnumber")

    community_read_only = enrollment.read_only
    if community_read_only:
        if not approved_report_number:
            return {
                "can_submit": False,
                "can_create_public": False,
                "approval_label": enrollment.label,
                "committee_name": enrollment.committee_name,
                "community_enrolled": False,
                "is_public_approved_record": False,
                "open_request": None,
                "approved_report_number": None,
                "approval_date": None,
                "committee_approval": {},
                "draft_record_id": None,
                "can_view_reviewed_version": False,
                "status_only": None,
            }
        can_submit = False
        can_create_public = False
    else:
        can_submit = _check_can_manage_community(community_id)
        can_create_public = _check_can_create_public(can_submit, ea, record_id)

    cern_scientific_community_id = current_app.config.get(
        "CDS_CERN_SCIENTIFIC_COMMUNITY_ID"
    )

    return {
        "can_submit": can_submit,
        "can_create_public": can_create_public,
        "approval_label": enrollment.label,
        "committee_name": enrollment.committee_name,
        "community_enrolled": True,
        "is_public_approved_record": False,
        "open_request": open_request,
        "approved_report_number": approved_report_number,
        "approval_date": ea.get("datetime"),
        "committee_approval": ea,
        "draft_record_id": None,
        "can_view_reviewed_version": False,
        "cern_scientific_community_id": cern_scientific_community_id,
        "status_only": _build_status_only(
            open_request, approved_report_number, ea
        ),
    }
