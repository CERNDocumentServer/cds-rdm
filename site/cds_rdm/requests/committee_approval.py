# -*- coding: utf-8 -*-
#
# This file is part of Invenio.
# Copyright (C) 2025 CERN.
#
# Invenio is free software; you can redistribute it and/or modify it
# under the terms of the GPL-2.0 License; see LICENSE file for more details.

"""Committee Approval request type."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Final

import requests
from flask import current_app
from flask_principal import Identity
from invenio_access.permissions import system_identity
from invenio_db import db
from invenio_drafts_resources.services.records.uow import ParentRecordCommitOp
from invenio_i18n import lazy_gettext as _
from invenio_notifications.services.uow import NotificationOp
from invenio_pidstore.models import PersistentIdentifier, PIDStatus
from invenio_rdm_records.proxies import current_rdm_records_service
from invenio_rdm_records.records.api import RDMRecord
from invenio_rdm_records.requests.base import BaseRequest as RDMBaseRequest
from invenio_records_resources.services.errors import PermissionDeniedError
from invenio_records_resources.services.uow import UnitOfWork
from invenio_requests.customizations import actions
from invenio_requests.proxies import current_requests_service
from marshmallow import ValidationError, fields

from cds_rdm.committee_approval_enrollments.utils import (
    get_committee_approval_enrollment,
)

from ..generators import (
    COMMITTEE_APPROVAL_GRANT_PERMISSION,
    EPWorkflowCommunityManager,
    committee_approval_grant_origin,
)
from ..notifications.committee_approval import (
    CommitteeApprovalAcceptNotificationBuilder,
    CommitteeApprovalActionNotificationOp,
    CommitteeApprovalDeclineNotificationBuilder,
    CommitteeApprovalRefereeAcceptNotificationBuilder,
    CommitteeApprovalRefereeDeclineNotificationBuilder,
    CommitteeApprovalSubmitNotificationBuilder,
)

# PID type stored in pidstore_pid.pid_type (VARCHAR(6) — keep ≤ 6 chars).
# The identifier scheme name in record metadata is "apprn" (no length limit).
APPRN_PID_TYPE = "apprn"


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _resolve_enrollment(request):
    """Resolve the enrollment (approval settings) of the request's topic record community.

    Validates that:
    - the topic record belongs to at least one community, and
    - that community is enrolled (see ``get_committee_approval_enrollment``).

    Raises ``ValueError`` with a descriptive message if either condition fails.
    """
    topic = request.topic.resolve()
    default_community_id = topic.parent.get("communities", {}).get("default", "")
    if not default_community_id:
        raise ValidationError(
            "The record is not part of any community. "
            "It must belong to a committee-approval-enabled community before submitting."
        )
    enrollment = get_committee_approval_enrollment(default_community_id)
    if enrollment:
        if enrollment.read_only:
            raise ValidationError(
                "This community's approval workflow is read-only. "
                "No new committee approval requests can be submitted."
            )
        return enrollment
    raise ValidationError(
        # TODO: do we need i18n for these errors?
        "The record's community is not enrolled in the committee approval workflow. "
        "Only records in committee-approval-enabled communities can be submitted."
    )


class CommitteeApprovalSubmitAction(actions.CreateAndSubmitAction):
    """Submit action — validate community enrollment and notify referees."""

    def execute(self, identity: Identity, uow: UnitOfWork) -> None:
        """Execute submit: validate community, store version ID, notify referees."""
        # Enforce that only community managers of enrolled communities (or system)
        # can submit. The base service only checks generic can_create.
        topic = self.request.topic.resolve()
        is_system = identity.id == "system"
        allowed = is_system or any(
            need in identity.provides
            for need in EPWorkflowCommunityManager().needs(record=topic)
        )
        if not allowed:
            raise PermissionDeniedError()

        # Fail fast: ensure the record belongs to an enrolled community before
        # the request is persisted as submitted.
        enrollment = _resolve_enrollment(self.request)

        # Only the enrollment's referee group may receive (and so accept) the
        # request, whatever receiver the caller passed.
        if self.request.receiver.reference_dict != {"group": enrollment.referee_group}:
            raise ValidationError(
                "Committee approval requests must be sent to the community's "
                "referee group."
            )

        # Reject if the parent already carries an approval report number.
        if (
            topic.parent.get("permission_flags", {})
            .get("committee_approval", {})
            .get("reportnumber")
        ):
            raise ValidationError(
                "A version of this record already has an approval report number assigned. "
                "A new committee approval request cannot be submitted."
            )

        # Reject if there is already a submitted (pending) request for ANY version
        # in the family — prevents parallel submissions from older/newer versions.
        parent_recids = []
        for family_rec in RDMRecord.get_records_by_parent(topic.parent):
            pid = PersistentIdentifier.query.filter_by(
                pid_type="recid",
                object_uuid=str(family_rec.id),
                object_type="rec",
            ).first()
            if pid:
                parent_recids.append(pid.pid_value)
        parent_recids = parent_recids or [topic["id"]]

        topic_query = " OR ".join(f'topic.record:"{r}"' for r in parent_recids)
        existing = list(
            current_requests_service.search(
                system_identity,
                params={
                    "q": (
                        f'({topic_query}) AND type:"committee-approval"'
                        ' AND status:"submitted"'
                    ),
                    "size": 1,
                },
            ).hits
        )
        if existing:
            raise ValidationError(
                "A committee approval request is already pending for this record."
            )

        # Grant the referee group read access scoped to this specific version.
        # The custom permission level + version UUID in origin mean only this
        # version satisfies EPRefereeVersionGrant — other versions are excluded.
        # The grant is removed on decline/cancel, but kept on accept so
        # referees can always see the version they approved.
        topic.parent.access.grants.create(
            subject_type="role",
            subject_id=enrollment.referee_group,
            permission=COMMITTEE_APPROVAL_GRANT_PERMISSION,
            # `topic.id` = uuid and `topic["id"]` = the PID 🙃
            origin=committee_approval_grant_origin(topic["id"], topic.versions.index),
        )
        uow.register(
            ParentRecordCommitOp(
                topic.parent,
                indexer_context=dict(service=current_rdm_records_service),
            )
        )

        uow.register(
            NotificationOp(
                CommitteeApprovalSubmitNotificationBuilder.build(
                    identity=identity,
                    request=self.request,
                )
            )
        )
        super().execute(identity, uow)


class CommitteeApprovalAcceptAction(actions.AcceptAction):
    """Accept action — auto-generate the approval report number and assign it."""

    def _enrollment(self):
        """Resolve the enrollment for this request (guaranteed at submit)."""
        return _resolve_enrollment(self.request)

    def _next_report_number(self, enrollment) -> str:
        """Return the next report number for this community without minting a PID.

        For the ``CERN-EP`` series the legacy counter is still the live issuer, so
        when the global ``CDS_EP_REPORTNUMBER_ALLOCATOR_URL`` is configured and the
        community's report-number ``prefix`` contains ``CERN-EP``, the number is
        reserved from that authoritative legacy endpoint (one serialized counter
        shared with legacy submissions → no duplicates). Every other series falls
        back to scanning the local ``apprn`` pidstore.

        Args:
          enrollment: the ``CommitteeApprovalEnrollment`` entry, which defines the
            prefix, whether the year is included, and the counter width.
        """
        scan_prefix = enrollment.report_number_scan_prefix()

        # TODO: remove this once EP approval existis only to the new system for all communities
        allocator_url = current_app.config.get("CDS_EP_REPORTNUMBER_ALLOCATOR_URL")
        if allocator_url and "CERN-EP" in scan_prefix:
            # Authoritative path: reserve from the single legacy counter so
            # legacy submissions and cds-rdm never emit duplicate numbers.
            return self._allocate_from_legacy(allocator_url)

        existing = PersistentIdentifier.query.filter(
            PersistentIdentifier.pid_type == APPRN_PID_TYPE,
            PersistentIdentifier.pid_value.like(f"{scan_prefix}%"),
        ).all()
        max_seq = max(
            (
                int(p.pid_value[len(scan_prefix) :])
                for p in existing
                if p.pid_value[len(scan_prefix) :].isdigit()
            ),
            default=0,
        )
        return enrollment.format_report_number(max_seq + 1)

    @staticmethod
    def _allocate_from_legacy(allocator_url: str) -> str:
        """Reserve the next report number from the legacy allocation endpoint.

        The legacy counter is the single source of truth during the transition
        period: it serializes allocation under a file lock and returns the fully
        formatted report number (e.g. ``CERN-EP-2026-042``), which we use
        verbatim. Raises ``ValidationError`` (aborting the accept) if the token
        is unset or the endpoint is unreachable/errors — we must never silently
        fall back to local numbering here, as that is exactly what causes the
        duplicates this bridge exists to prevent.
        """
        token = current_app.config.get("CDS_EP_REPORTNUMBER_ALLOCATOR_TOKEN")
        if not token:
            raise ValidationError(
                "CDS_EP_REPORTNUMBER_ALLOCATOR_TOKEN is not configured; "
                "cannot reserve an approval report number."
            )
        try:
            resp = requests.post(
                allocator_url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
            )
        except requests.RequestException as exc:
            raise ValidationError(
                "Could not reach the report-number allocation service; "
                "the approval was not completed. Please retry."
            ) from exc
        if resp.status_code != 200:
            raise ValidationError(
                "Report-number allocation service returned "
                f"{resp.status_code}: {resp.text.strip()}"
            )
        report_number = resp.text.strip()
        if not report_number:
            raise ValidationError(
                "Report-number allocation service returned an empty response."
            )
        return report_number

    def _issue_report_number(self, enrollment, record_uuid: str) -> str:
        """Generate the next report number and mint its PID.

        Delegates number generation to ``_next_report_number`` (testable
        independently) then registers the result in pidstore.
        """
        report_number = self._next_report_number(enrollment)
        PersistentIdentifier.create(
            pid_type=APPRN_PID_TYPE,
            pid_value=report_number,
            object_type="rec",
            object_uuid=record_uuid,
            status=PIDStatus.REGISTERED,
        )
        return report_number

    def execute(self, identity: Identity, uow: UnitOfWork) -> None:
        """Execute accept: mint report number and write committee_approval to the parent.

        All versions in the family share the same parent, so a single write is
        visible to every version — no propagation or edit/publish cycle needed.
        The apprn metadata identifier is NOT added here; it is only added by
        CommitteeApprovalComponent when the public approved record is created
        (detected by the presence of source_internal_version on the public parent).
        """
        enrollment = self._enrollment()
        topic = self.request.topic.resolve()
        report_number = self._issue_report_number(enrollment, str(topic.id))

        # Write committee_approval into permission_flags — single source of truth.
        pf = topic.parent.get("permission_flags") or {}
        pf["committee_approval"] = {
            "reportnumber": [report_number],
            "datetime": datetime.now(timezone.utc).isoformat(),
            "approved_internal_version": topic["id"],
        }
        topic.parent["permission_flags"] = pf

        # Flush the parent and defer the DB commit to the UoW so that the
        # parent write, the PID insert, and the request status update all land
        # in the same transaction. Uniqueness of the report number is guaranteed
        # upstream by the legacy counter (serialized under a file lock); if this
        # transaction rolls back, the allocated number is simply skipped (a gap),
        # which is acceptable for report numbers.
        uow.register(
            ParentRecordCommitOp(
                topic.parent,
                indexer_context=dict(service=current_rdm_records_service),
            )
        )

        # Store on the request payload so the UI can display it.
        self.request["payload"]["approved_report_number"] = report_number

        # The comment left with the action (if any) is added to the emails.
        for builder in (
            CommitteeApprovalAcceptNotificationBuilder,
            CommitteeApprovalRefereeAcceptNotificationBuilder,
        ):
            uow.register(
                CommitteeApprovalActionNotificationOp(
                    builder.build(identity=identity, request=self.request),
                    self.request,
                )
            )
        super().execute(identity, uow)


def _remove_committee_approval_grant(request, uow):
    """Remove the committee approval referee grant from the record's parent."""
    topic = request.topic.resolve()
    origin = committee_approval_grant_origin(topic["id"], topic.versions.index)
    topic.parent.access.grants[:] = [
        g for g in topic.parent.access.grants if g.origin != origin
    ]
    uow.register(
        ParentRecordCommitOp(
            topic.parent,
            indexer_context=dict(service=current_rdm_records_service),
        )
    )


class CommitteeApprovalDeclineAction(actions.DeclineAction):
    """Decline action — revoke referee access and notify the submitter."""

    def execute(self, identity: Identity, uow: UnitOfWork) -> None:
        """Execute decline."""
        _remove_committee_approval_grant(self.request, uow)
        # The comment left with the action (if any) is added to the emails.
        for builder in (
            CommitteeApprovalDeclineNotificationBuilder,
            CommitteeApprovalRefereeDeclineNotificationBuilder,
        ):
            uow.register(
                CommitteeApprovalActionNotificationOp(
                    builder.build(identity=identity, request=self.request),
                    self.request,
                )
            )
        super().execute(identity, uow)


class CommitteeApprovalCancelAction(actions.CancelAction):
    """Cancel action — revoke referee access."""

    def execute(self, identity: Identity, uow: UnitOfWork) -> None:
        """Execute cancel."""
        _remove_committee_approval_grant(self.request, uow)
        super().execute(identity, uow)


class CommitteeApprovalRequest(RDMBaseRequest):
    """Committee Approval request type.

    Allows community managers of enrolled communities to request committee
    approval for a specific record version. On acceptance CDS auto-generates
    a report number (e.g. CERN-EP-2026-001) and assigns it to the record.
    """

    type_id: Final[str] = "committee-approval"
    name: Final[str] = _("Committee Approval")

    available_actions: Final[dict] = {
        **RDMBaseRequest.available_actions,
        "create": CommitteeApprovalSubmitAction,
        "accept": CommitteeApprovalAcceptAction,
        "decline": CommitteeApprovalDeclineAction,
        "cancel": CommitteeApprovalCancelAction,
    }

    available_statuses: Final[dict] = {
        **RDMBaseRequest.available_statuses,
    }

    creator_can_be_none: Final[bool] = False
    topic_can_be_none: Final[bool] = False
    receiver_can_be_none: Final[bool] = False

    allowed_creator_ref_types: Final[list] = ["user"]
    allowed_receiver_ref_types: Final[list] = ["group"]
    allowed_topic_ref_types: Final[list] = ["record"]

    # Enabling read permission via ``can_view_committee_approval_request``.
    needs_context: Final[dict] = {
        "record_permission": "view_committee_approval_request"
    }
    resolve_topic_needs: Final[bool] = True

    # Payload fields collected from the submission form.
    payload_schema: Final[dict] = {
        # Captured at submission for request-page and email display.
        "approval_label": fields.Str(load_default=None),
        # Populated on accept by the system.
        "approved_report_number": fields.Str(load_default=None),
        # Form fields.
        "rapid_approval": fields.Bool(load_default=False),
        "cb_review_completed": fields.Bool(load_default=False),
        "cb_process_type": fields.Str(load_default=None),  # "standard" | "accelerated"
        "paper_signed": fields.Bool(load_default=True),
        "num_non_signers": fields.Int(load_default=0),
        "controversy": fields.Bool(load_default=False),
        "additional_communication": fields.Str(load_default=None),
    }
