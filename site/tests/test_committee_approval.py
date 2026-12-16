# -*- coding: utf-8 -*-
#
# Copyright (C) 2025 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""Integration tests for the Committee Approval workflow."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import jinja2
import pytest
import requests
from flask_principal import RoleNeed
from invenio_access.permissions import system_identity
from invenio_communities.generators import CommunityRoleNeed
from invenio_db import db
from invenio_notifications.models import Notification, Recipient
from invenio_pidstore.models import PersistentIdentifier, PIDStatus
from invenio_rdm_records.proxies import current_rdm_records
from invenio_rdm_records.records.api import RDMRecord
from invenio_rdm_records.services.errors import ValidationErrorWithMessageAsList
from invenio_records_resources.services.errors import (
    PermissionDeniedError,
    RecordPermissionDeniedError,
)
from invenio_requests.proxies import (
    current_request_type_registry,
    current_requests_service,
)
from invenio_users_resources.records.api import UserAggregate
from marshmallow import ValidationError

from cds_rdm.committee_approval_enrollments.models import CommitteeApprovalEnrollment
from cds_rdm.generators import (
    COMMITTEE_APPROVAL_GRANT_PERMISSION,
    committee_approval_grant_origin,
)
from cds_rdm.notifications import generators
from cds_rdm.notifications.committee_approval import (
    CommitteeApprovalAcceptNotificationBuilder,
    CommitteeApprovalDeclineNotificationBuilder,
    CommitteeApprovalRefereeAcceptNotificationBuilder,
    CommitteeApprovalRefereeDeclineNotificationBuilder,
    CommitteeApprovalSubmitNotificationBuilder,
)
from cds_rdm.notifications.generators import GroupEmailRecipientGenerator
from cds_rdm.requests.committee_approval import (
    APPRN_PID_TYPE,
    CommitteeApprovalAcceptAction,
)
from cds_rdm.requests.committee_approval_state import _build_status_only
from cds_rdm.schemes import is_approval_report_number

from .conftest import _publish_record_in_community

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

YEAR = date.today().year
EP_RN_CONFIG = CommitteeApprovalEnrollment(
    report_number_prefix="CERN-EP",
    report_number_include_year=True,
    report_number_counter_digits=3,
)
TH_RN_CONFIG = CommitteeApprovalEnrollment(
    report_number_prefix="CERN-TH",
    report_number_include_year=True,
    report_number_counter_digits=3,
)
EP_GROUP_NAME = "cds-ph-ep-publication"


# ---------------------------------------------------------------------------
# Local fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def ep_request_payload():
    """Minimal valid EP approval request payload."""
    return {
        "payload": {
            "experiment": "ATLAS",
            "submitted_by": "Jane Doe",
            "role": "Author",
            "publication_title": "Search for new physics at the LHC",
        }
    }


@pytest.fixture()
def ep_referee(UserFixture, ep_referee_group, app, db):
    """A user that is a member of the EP referee group.

    The RoleNeed is injected directly — going through the full group membership
    flow is out of scope for these tests.
    """

    u = UserFixture(
        email="ep-referee@inveniosoftware.org",
        password="ep-referee",
        preferences={
            "visibility": "public",
            "email_visibility": "restricted",
            "notifications": {"enabled": True},
        },
        active=True,
        confirmed=True,
    )
    u.create(app, db)
    UserAggregate.index.refresh()

    u.identity.provides.add(RoleNeed(EP_GROUP_NAME))
    return u


@pytest.fixture()
def community_manager(UserFixture, committee_enrolled_community, app, db):
    """A user with community-manager role in the EP-enrolled community.

    The CommunityRoleNeed is injected directly into the identity because
    user membership goes through invite→accept (out of scope here).
    """
    u = UserFixture(
        email="ep-manager@inveniosoftware.org",
        password="ep-manager",
        preferences={
            "visibility": "public",
            "email_visibility": "restricted",
            "notifications": {"enabled": True},
        },
        active=True,
        confirmed=True,
    )
    u.create(app, db)
    UserAggregate.index.refresh()
    u.identity.provides.add(
        CommunityRoleNeed(str(committee_enrolled_community.id), "manager")
    )
    return u


# ---------------------------------------------------------------------------
# GroupEmailRecipientGenerator (pure unit)
# ---------------------------------------------------------------------------


def test_build_status_only_branches():
    """status_only copy matches pending/accepted/published/declined priority."""
    from invenio_app.factory import create_app

    # Plain app context (gettext); avoids search-index setup from the app fixture.
    flask_app = create_app()
    with flask_app.app_context():
        assert _build_status_only(None, None, {}, "EP Board") is None
        assert _build_status_only({"status": "cancelled"}, [], {}, "EP Board") is None

        published = _build_status_only(
            {"status": "accepted"},
            ["CERN-EP-2026-001"],
            {"approved_public_version": "abc-123"},
            "EP Board",
        )
        assert published == {
            "public_recid": "abc-123",
            "link_text": "View published record",
        }

        accepted = _build_status_only(
            {"status": "submitted"}, ["CERN-EP-2026-001", "X"], {}, "EP Board"
        )
        assert accepted == {
            "text": "Accepted",
            "icon": "check",
            "description": "CERN-EP-2026-001, X",
        }

        submitted = _build_status_only(
            {"status": "submitted"}, [], {}, "EP Board"
        )
        assert submitted["text"] == "Waiting for EP Board approval"
        assert "awaiting committee review" in submitted["info"]
        assert "icon" not in submitted

        declined = _build_status_only({"status": "declined"}, [], {}, "EP Board")
        assert declined["text"] == "Declined"
        assert "submit again" in declined["info"]
        assert "icon" not in declined


def test_group_email_recipient_generator_adds_cern_email():
    """Generator produces a Recipient with the e-group mailing address.

    After EntityResolve the context holds the serialized group dict returned
    by GroupsService.read().to_dict() — simulate that with a plain dict.
    """
    notification = Notification(
        type="committee-approval-request.submit",
        context={
            "request": {
                "receiver": {"id": "ep-referee-group", "name": "ep-referee-group"}
            }
        },
    )
    gen = GroupEmailRecipientGenerator("request.receiver")
    result = gen(notification, {})

    assert result == {
        "ep-referee-group": Recipient(data={"email": "ep-referee-group@cern.ch"})
    }


def test_group_email_recipient_generator_no_name_returns_empty():
    """Generator is a no-op when the resolved group dict has no name."""
    notification = Notification(
        type="committee-approval-request.submit",
        context={"request": {"receiver": {}}},
    )
    gen = GroupEmailRecipientGenerator("request.receiver")
    result = gen(notification, {})

    assert result == {}


# ---------------------------------------------------------------------------
# EPWorkflowCommunityMembersRecipient
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("enrolled", "expected_recipients"),
    [
        (True, {"manager-id", "owner-id"}),
        (False, set()),
    ],
)
def test_ep_community_members_recipient_generator(
    monkeypatch, enrolled, expected_recipients
):
    """Accept and decline notify managers and owners only for an enrolled community.

    The submitter and the referee e-group are always included. Curators and
    readers are not.
    """
    members = {
        "manager-id": "manager",
        "owner-id": "owner",
        "curator-id": "curator",
        "reader-id": "reader",
    }

    class FakeCommunityMembersRecipient:
        """Adds the members whose role is one of the requested ``roles``."""

        def __init__(self, key, roles=None):
            self.key = key
            self.roles = roles

        def __call__(self, notification, recipients):
            for user_id, role in members.items():
                if role in self.roles:
                    recipients[user_id] = Recipient(data={"id": user_id})
            return recipients

    monkeypatch.setattr(
        generators, "CommunityMembersRecipient", FakeCommunityMembersRecipient
    )
    monkeypatch.setattr(
        generators,
        "get_committee_approval_enrollment",
        lambda community_id: (
            SimpleNamespace(label="EP approval")
            if enrolled and community_id == "community-1"
            else None
        ),
    )

    record = SimpleNamespace(parent={"communities": {"default": "community-1"}})
    for builder in (
        CommitteeApprovalAcceptNotificationBuilder,
        CommitteeApprovalDeclineNotificationBuilder,
    ):
        notification = Notification(
            type=builder.type,
            context={
                "request": {
                    "created_by": {"id": "submitter"},
                    "receiver": {"id": EP_GROUP_NAME, "name": EP_GROUP_NAME},
                    "topic": record,
                }
            },
        )
        recipients = builder.build_recipients(notification)

        # The referee e-group gets its own notification (and template).
        assert set(recipients) == {*expected_recipients, "submitter"}


@pytest.mark.parametrize(
    "builder",
    [
        CommitteeApprovalRefereeAcceptNotificationBuilder,
        CommitteeApprovalRefereeDeclineNotificationBuilder,
    ],
)
def test_referee_notification_builders_notify_only_the_referee_group(builder):
    """The referee accept/decline notifications go to the e-group only."""
    notification = Notification(
        type=builder.type,
        context={
            "request": {
                "created_by": {"id": "submitter"},
                "receiver": {"id": EP_GROUP_NAME, "name": EP_GROUP_NAME},
            }
        },
    )
    recipients = builder.build_recipients(notification)

    assert builder.type.endswith(".referees")
    assert recipients == {
        EP_GROUP_NAME: Recipient(data={"email": f"{EP_GROUP_NAME}@cern.ch"})
    }


# ---------------------------------------------------------------------------
# Accept/decline notifications (templates, pure unit)
# ---------------------------------------------------------------------------

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates" / "semantic-ui"
REQUEST_LINK = "https://cds.test/me/requests/req-1"
RECORD_LINK = "https://cds.test/records/rec-1"


def _render(notification_type, message=None, payload=None, topic=None):
    """Render all blocks of a committee approval notification template."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        undefined=jinja2.StrictUndefined,
    )
    env.globals["_"] = lambda text: text
    env.globals["config"] = {
        "SITE_UI_URL": "https://cds.test",
        "CDS_SERVICE_ELEMENT_URL": "https://help.test",
    }
    context = {
        "request": {
            "id": "req-1",
            "payload": payload
            or {
                "approval_label": "EP approval",
                "approved_report_number": f"CERN-EP-{YEAR}-001",
            },
            "topic": topic or {"id": "rec-1", "metadata": {"title": "A paper"}},
        }
    }
    if message:
        context["message"] = message
    template = env.get_template(f"invenio_notifications/{notification_type}.jinja")
    ctx = template.new_context(
        {
            "notification": SimpleNamespace(context=context),
            "recipient": SimpleNamespace(data={"email": "someone@cern.ch"}),
        }
    )
    list(template.root_render_func(ctx))
    return {block: "".join(func(ctx)) for block, func in template.blocks.items()}


@pytest.mark.parametrize(
    ("notification_type", "greeting", "has_record_link"),
    [
        (
            CommitteeApprovalAcceptNotificationBuilder.type,
            "Dear community managers and owners",
            True,
        ),
        (
            CommitteeApprovalDeclineNotificationBuilder.type,
            "Dear community managers and owners",
            True,
        ),
        (CommitteeApprovalRefereeAcceptNotificationBuilder.type, "Dear referees", True),
        # Referees lose access to the record on decline: no record link.
        (
            CommitteeApprovalRefereeDeclineNotificationBuilder.type,
            "Dear referees",
            False,
        ),
    ],
)
def test_action_templates(notification_type, greeting, has_record_link):
    """Greeting, links and the action comment (only when there is one)."""
    with_comment = _render(notification_type, "<p>Please fix <b>section 2</b>.</p>")
    without_comment = _render(notification_type)

    for body in ("html_body", "plain_body", "md_body"):
        assert greeting in with_comment[body]
        assert REQUEST_LINK in with_comment[body]
        assert (RECORD_LINK in with_comment[body]) is has_record_link
        assert "Comment:" in with_comment[body]
        assert "Comment:" not in without_comment[body]
    assert "<b>section 2</b>" in with_comment["html_body"]
    assert "Please fix section 2." in with_comment["plain_body"]
    # Only the submitter and community managers/owners must create the public
    # version, so only their accept email reminds them of this final step.
    has_reminder = notification_type == CommitteeApprovalAcceptNotificationBuilder.type
    for body in ("html_body", "plain_body", "md_body"):
        assert ("not the final step" in without_comment[body]) is has_reminder


def test_submit_template_shows_experiment_and_approval_details():
    """Referees see the experiment and the sign-off answers in the email."""
    payload = {
        "rapid_approval": True,
        "cb_review_completed": True,
        "cb_process_type": "accelerated",
        "paper_signed": False,
        "num_non_signers": 3,
        "controversy": True,
        "additional_communication": "Needed for the conference",
    }
    topic = {
        "id": "rec-1",
        "metadata": {"title": "A paper"},
        "custom_fields": {
            "cern:experiments": [
                {"id": "ATLAS", "title": {"en": "ATLAS"}},
                {"id": "CMS"},
            ]
        },
    }
    rendered = _render(
        CommitteeApprovalSubmitNotificationBuilder.type,
        payload=payload,
        topic=topic,
    )

    for body in ("html_body", "plain_body", "md_body"):
        text = rendered[body]
        assert "Dear referees" in text
        assert "Experiment:" in text and "ATLAS, CMS" in text
        assert "Rapid approval:" in text and "Requested" in text
        assert "Yes (accelerated)" in text
        assert "No (3 non-signer(s))" in text
        assert "Controversy:" in text
        assert "Needed for the conference" in text

    no_experiment = _render(
        CommitteeApprovalSubmitNotificationBuilder.type,
        payload=payload,
    )
    assert "Experiment:" not in no_experiment["plain_body"]


# ---------------------------------------------------------------------------
# Scheme validator tests (pure unit)
# ---------------------------------------------------------------------------


def test_approval_rn_valid_ep_format():
    """Standard CERN-EP format validates correctly."""
    assert is_approval_report_number(f"CERN-EP-{YEAR}-001")
    assert is_approval_report_number(f"CERN-EP-{YEAR}-42")
    assert is_approval_report_number(f"CERN-EP-{YEAR}-999")


def test_approval_rn_valid_th_format():
    """Theory department format validates correctly."""
    assert is_approval_report_number(f"CERN-TH-{YEAR}-001")
    assert is_approval_report_number("CERN-TH-2099-100")


def test_approval_rn_invalid_formats():
    """Various invalid formats are rejected."""
    assert not is_approval_report_number(f"cern-ep-{YEAR}-001")  # lowercase
    assert not is_approval_report_number("CERN-EP-26-001")  # 2-digit year
    assert not is_approval_report_number(f"CERN-EP-{YEAR}")  # missing seq
    assert not is_approval_report_number(f"{YEAR}-001")  # missing prefix
    assert not is_approval_report_number("")  # empty
    assert not is_approval_report_number(f"CERN-EP-{YEAR}-abc")  # non-numeric seq


# ---------------------------------------------------------------------------
# Request type registration
# ---------------------------------------------------------------------------


def test_committee_approval_request_type_is_registered(app):
    """CommitteeApprovalRequest must be discoverable via the request type registry."""
    request_type = current_request_type_registry.lookup(
        "committee-approval", quiet=True
    )
    assert request_type is not None
    assert request_type.type_id == "committee-approval"


# ---------------------------------------------------------------------------
# Report number generation
# ---------------------------------------------------------------------------


def test_generate_report_number_first_of_year(app, db):
    """First number minted in a year produces seq=1."""
    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    assert action._next_report_number(EP_RN_CONFIG) == f"CERN-EP-{YEAR}-001"


def test_generate_report_number_sequential_increment(app, db):
    """Each call increments the sequence based on existing PIDs."""
    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    prefix = f"CERN-EP-{YEAR}-"

    for seq in ("001", "002"):
        PersistentIdentifier.create(
            pid_type=APPRN_PID_TYPE,
            pid_value=f"{prefix}{seq}",
            object_type="rec",
            object_uuid="00000000-0000-0000-0000-000000000001",
            status=PIDStatus.REGISTERED,
        )
    db.session.commit()

    assert action._next_report_number(EP_RN_CONFIG) == f"CERN-EP-{YEAR}-003"


def test_generate_report_number_independent_prefix_counters(app, db):
    """EP and TH patterns use independent counters — no cross-contamination."""
    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)

    PersistentIdentifier.create(
        pid_type=APPRN_PID_TYPE,
        pid_value=f"CERN-EP-{YEAR}-001",
        object_type="rec",
        object_uuid="00000000-0000-0000-0000-000000000002",
        status=PIDStatus.REGISTERED,
    )
    db.session.commit()

    assert action._next_report_number(EP_RN_CONFIG) == f"CERN-EP-{YEAR}-002"
    assert action._next_report_number(TH_RN_CONFIG) == f"CERN-TH-{YEAR}-001"


# ---------------------------------------------------------------------------
# Report number generation via the authoritative legacy allocator
# ---------------------------------------------------------------------------


class _FakeResp:
    """Minimal stand-in for a requests.Response."""

    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


ALLOCATOR_URL = "https://legacy/get-next-report-number"


def _enable_allocator(app, monkeypatch, token="s3cret"):
    """Turn on the global legacy allocator for the duration of a test."""
    monkeypatch.setitem(app.config, "CDS_EP_REPORTNUMBER_ALLOCATOR_URL", ALLOCATOR_URL)
    monkeypatch.setitem(app.config, "CDS_EP_REPORTNUMBER_ALLOCATOR_TOKEN", token)


def test_next_report_number_uses_legacy_allocator_for_ep(app, db, monkeypatch):
    """A CERN-EP prefix with the global allocator set gets the number verbatim."""
    captured = {}

    def fake_post(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _FakeResp(200, f"CERN-EP-{YEAR}-042\n")

    monkeypatch.setattr("cds_rdm.requests.committee_approval.requests.post", fake_post)
    _enable_allocator(app, monkeypatch)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    assert action._next_report_number(EP_RN_CONFIG) == f"CERN-EP-{YEAR}-042"
    assert captured["url"] == ALLOCATOR_URL
    assert captured["headers"]["Authorization"] == "Bearer s3cret"


def test_next_report_number_non_ep_prefix_ignores_allocator(app, db, monkeypatch):
    """A non CERN-EP prefix keeps scanning locally even when the allocator is on."""
    called = {"n": 0}

    def fake_post(*a, **k):
        called["n"] += 1
        return _FakeResp(200, "SHOULD-NOT-BE-USED")

    monkeypatch.setattr("cds_rdm.requests.committee_approval.requests.post", fake_post)
    _enable_allocator(app, monkeypatch)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    assert action._next_report_number(TH_RN_CONFIG) == f"CERN-TH-{YEAR}-001"
    assert called["n"] == 0


def test_next_report_number_scans_when_allocator_url_unset(app, db, monkeypatch):
    """A CERN-EP prefix falls back to the local scan when no URL is configured."""
    called = {"n": 0}

    def fake_post(*a, **k):
        called["n"] += 1
        return _FakeResp(200, "SHOULD-NOT-BE-USED")

    monkeypatch.setattr("cds_rdm.requests.committee_approval.requests.post", fake_post)
    monkeypatch.setitem(app.config, "CDS_EP_REPORTNUMBER_ALLOCATOR_URL", None)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    assert action._next_report_number(EP_RN_CONFIG) == f"CERN-EP-{YEAR}-001"
    assert called["n"] == 0


def test_next_report_number_legacy_requires_token(app, db, monkeypatch):
    """A missing token aborts rather than falling back to local numbering."""
    monkeypatch.setattr(
        "cds_rdm.requests.committee_approval.requests.post",
        lambda *a, **k: _FakeResp(200, f"CERN-EP-{YEAR}-001"),
    )
    _enable_allocator(app, monkeypatch, token=None)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    with pytest.raises(ValidationError):
        action._next_report_number(EP_RN_CONFIG)


def test_next_report_number_legacy_raises_on_error_status(app, db, monkeypatch):
    """A non-200 from the allocator aborts the allocation."""
    monkeypatch.setattr(
        "cds_rdm.requests.committee_approval.requests.post",
        lambda *a, **k: _FakeResp(503, "[ERROR] not configured"),
    )
    _enable_allocator(app, monkeypatch)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    with pytest.raises(ValidationError):
        action._next_report_number(EP_RN_CONFIG)


def test_next_report_number_legacy_raises_when_unreachable(app, db, monkeypatch):
    """A network error aborts the allocation (never silently local-numbers)."""

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("allocator down")

    monkeypatch.setattr("cds_rdm.requests.committee_approval.requests.post", boom)
    _enable_allocator(app, monkeypatch)

    action = CommitteeApprovalAcceptAction.__new__(CommitteeApprovalAcceptAction)
    with pytest.raises(ValidationError):
        action._next_report_number(EP_RN_CONFIG)


# ---------------------------------------------------------------------------
# Full workflow: submit → accept (enrolled community)
# ---------------------------------------------------------------------------


def test_committee_approval_submit_accept_assigns_report_number(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    app,
    db,
):
    """Submit → accept: report number is auto-generated and stored on the request."""
    request_type = current_request_type_registry.lookup("committee-approval")

    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )

    assert request.data["status"] == "submitted"

    accepted = current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action="accept",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    assert accepted.data["status"] == "accepted"
    report_number = accepted.data["payload"]["approved_report_number"]
    assert report_number == f"CERN-EP-{YEAR}-001"

    pid = PersistentIdentifier.query.filter_by(
        pid_type=APPRN_PID_TYPE, pid_value=report_number
    ).one()
    assert str(pid.object_uuid) == str(record_in_enrolled_community._record.id)


def test_committee_approval_second_request_increments_sequence(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    committee_enrolled_community,
    minimal_restricted_record,
    app,
    db,
):
    """A second accepted request gets the next sequential report number."""
    request_type = current_request_type_registry.lookup("committee-approval")

    r1 = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )
    current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=r1.id,
        action="accept",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    # Second record in the same enrolled community.

    service = current_rdm_records.records_service
    record2 = _publish_record_in_community(
        community_manager.identity,
        minimal_restricted_record,
        committee_enrolled_community,
        service,
    )

    r2 = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record2.id},
    )
    accepted2 = current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=r2.id,
        action="accept",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    assert accepted2.data["payload"]["approved_report_number"] == f"CERN-EP-{YEAR}-002"


# ---------------------------------------------------------------------------
# Full workflow: submit → decline (enrolled community)
# ---------------------------------------------------------------------------


def test_committee_approval_submit_decline(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    app,
    db,
):
    """Submit → decline: status is declined and no report number is issued."""
    request_type = current_request_type_registry.lookup("committee-approval")

    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )
    assert request.data["status"] == "submitted"

    declined = current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action="decline",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    assert declined.data["status"] == "declined"
    assert declined.data["payload"].get("approved_report_number") is None
    assert PersistentIdentifier.query.filter_by(pid_type=APPRN_PID_TYPE).count() == 0


@pytest.mark.parametrize("action", ["accept", "decline"])
def test_committee_approval_action_notifies_users_and_referees_with_comment(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    monkeypatch,
    action,
    app,
    db,
):
    """Accept/decline send one notification to users and one to the referees.

    Both carry the comment left with the action.
    """
    sent = []
    monkeypatch.setattr(
        "invenio_notifications.services.uow.broadcast_notification",
        SimpleNamespace(delay=sent.append),
    )
    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=current_request_type_registry.lookup("committee-approval"),
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )
    comment = "<p>Please see the referee report.</p>"

    current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action=action,
        data={"payload": {"content": comment, "format": "html"}},
    )

    action_notifications = {
        n["type"]: n
        for n in sent
        if n["type"].startswith(f"committee-approval-request.{action}")
    }
    assert set(action_notifications) == {
        f"committee-approval-request.{action}",
        f"committee-approval-request.{action}.referees",
    }
    for notification in action_notifications.values():
        assert notification["context"]["message"] == comment


# ---------------------------------------------------------------------------
# Community enrollment validation
# ---------------------------------------------------------------------------


def test_committee_approval_submit_raises_for_record_without_community(
    minimal_restricted_record, uploader, ep_referee_group, app, db
):
    """Submit raises ValidationError when the record belongs to no community."""
    service = current_rdm_records.records_service
    draft = service.create(uploader.identity, minimal_restricted_record)
    record = service.publish(uploader.identity, id_=draft.id)

    request_type = current_request_type_registry.lookup("committee-approval")
    with pytest.raises(ValidationError, match="not part of any community"):
        current_requests_service.create(
            identity=system_identity,
            data={
                "payload": {
                    "experiment": "OTHER",
                    "submitted_by": "Someone",
                    "role": "Author",
                    "publication_title": "A paper",
                }
            },
            request_type=request_type,
            receiver={"group": EP_GROUP_NAME},
            topic={"record": record.id},
        )


def test_committee_approval_submit_raises_for_non_enrolled_community(
    record_in_non_enrolled_community, uploader, ep_referee_group, app, db
):
    """Submit raises ValidationError when the record's community is not enrolled."""
    request_type = current_request_type_registry.lookup("committee-approval")
    with pytest.raises(
        ValidationError, match="not enrolled in the committee approval workflow"
    ):
        current_requests_service.create(
            identity=system_identity,
            data={
                "payload": {
                    "experiment": "OTHER",
                    "submitted_by": "Someone",
                    "role": "Author",
                    "publication_title": "A paper",
                }
            },
            request_type=request_type,
            receiver={"group": EP_GROUP_NAME},
            topic={"record": record_in_non_enrolled_community.id},
        )


# ---------------------------------------------------------------------------
# CommitteeApprovalComponent — apprn identifier derived from parent committee_approval
# ---------------------------------------------------------------------------


def test_apprn_migrated_single_record_flow(
    minimal_restricted_record, uploader, app, db
):
    """Migration case: apprn persists on a single record across edit/publish cycles.

    migrate_cdsrn_to_apprn.py sets source_internal_version = own recid on the
    parent, which is the sentinel CommitteeApprovalComponent uses to decide
    whether to keep the apprn identifier.  Without it the identifier would be
    stripped on the next publish.
    """
    service = current_rdm_records.records_service
    report_number = f"CERN-EP-{YEAR}-001"

    draft = service.create(uploader.identity, minimal_restricted_record)
    record = service.publish(uploader.identity, id_=draft.id)

    # Simulate what migrate_cdsrn_to_apprn.py writes on the parent.
    # source_internal_version = own recid because there is no separate public copy.
    pid_obj = PersistentIdentifier.get("recid", record.id)
    rec_obj = RDMRecord.get_record(pid_obj.object_uuid)
    pf = rec_obj.parent.get("permission_flags") or {}
    pf["committee_approval"] = {
        "reportnumber": [report_number],
        "source_internal_version": record.id,
    }
    rec_obj.parent["permission_flags"] = pf
    rec_obj.parent.commit()
    db.session.commit()

    # First edit+publish: apprn must appear.
    sys_draft = service.edit(system_identity, id_=record.id)
    record = service.publish(system_identity, id_=sys_draft.id)
    apprn_ids = [
        i
        for i in record.data.get("metadata", {}).get("identifiers", [])
        if i.get("scheme") == "apprn"
    ]
    assert len(apprn_ids) == 1 and apprn_ids[0]["identifier"] == report_number

    # Second edit+publish: apprn must persist across further metadata edits.
    sys_draft2 = service.edit(system_identity, id_=record.id)
    record2 = service.publish(system_identity, id_=sys_draft2.id)
    apprn_ids2 = [
        i
        for i in record2.data.get("metadata", {}).get("identifiers", [])
        if i.get("scheme") == "apprn"
    ]
    assert len(apprn_ids2) == 1 and apprn_ids2[0]["identifier"] == report_number


def test_apprn_two_record_flow(minimal_restricted_record, uploader, app, db):
    """Two-record flow: apprn lives only on the public copy, never on the internal record.

    After committee approval the internal parent has approved_internal_version but
    NOT source_internal_version, so CommitteeApprovalComponent._should_sync_apprn
    returns False and apprn is never added — whether or not a public copy exists yet.

    The public copy gets source_internal_version from views.py, so it carries apprn.
    """
    service = current_rdm_records.records_service
    report_number = f"CERN-EP-{YEAR}-002"

    # Create and publish the internal record.
    draft = service.create(uploader.identity, minimal_restricted_record)
    internal = service.publish(uploader.identity, id_=draft.id)

    internal_pid = PersistentIdentifier.get("recid", internal.id)
    internal_rec_obj = RDMRecord.get_record(internal_pid.object_uuid)

    # After committee approval: approved_internal_version set, no source_internal_version.
    pf = internal_rec_obj.parent.get("permission_flags") or {}
    pf["committee_approval"] = {
        "reportnumber": [report_number],
        "approved_internal_version": internal.id,
    }
    internal_rec_obj.parent["permission_flags"] = pf
    internal_rec_obj.parent.commit()
    db.session.commit()

    # Edit+publish internal before public record exists: apprn must NOT appear.
    sys_draft = service.edit(system_identity, id_=internal.id)
    internal_v2 = service.publish(system_identity, id_=sys_draft.id)
    apprn_ids = [
        i
        for i in internal_v2.data.get("metadata", {}).get("identifiers", [])
        if i.get("scheme") == "apprn"
    ]
    assert apprn_ids == []

    # After public record is created views.py writes approved_public_version back.
    # Internal record still must not carry apprn.
    pf["committee_approval"] = {
        "reportnumber": [report_number],
        "approved_internal_version": internal.id,
        "approved_public_version": "9999999",
    }
    internal_rec_obj.parent["permission_flags"] = pf
    internal_rec_obj.parent.commit()
    db.session.commit()

    sys_draft2 = service.edit(system_identity, id_=internal.id)
    internal_v3 = service.publish(system_identity, id_=sys_draft2.id)
    apprn_ids2 = [
        i
        for i in internal_v3.data.get("metadata", {}).get("identifiers", [])
        if i.get("scheme") == "apprn"
    ]
    assert apprn_ids2 == []

    # Create the public copy with source_internal_version set (as views.py does).
    pub_draft = service.create(uploader.identity, minimal_restricted_record)
    public = service.publish(uploader.identity, id_=pub_draft.id)

    public_pid = PersistentIdentifier.get("recid", public.id)
    public_rec_obj = RDMRecord.get_record(public_pid.object_uuid)
    pf2 = public_rec_obj.parent.get("permission_flags") or {}
    pf2["committee_approval"] = {
        "reportnumber": [report_number],
        "source_internal_version": internal.id,
    }
    public_rec_obj.parent["permission_flags"] = pf2
    public_rec_obj.parent.commit()
    db.session.commit()

    sys_draft3 = service.edit(system_identity, id_=public.id)
    public_v2 = service.publish(system_identity, id_=sys_draft3.id)
    apprn_ids3 = [
        i
        for i in public_v2.data.get("metadata", {}).get("identifiers", [])
        if i.get("scheme") == "apprn"
    ]
    assert len(apprn_ids3) == 1 and apprn_ids3[0]["identifier"] == report_number


# ---------------------------------------------------------------------------
# Permissions: who can submit an EP approval request
# ---------------------------------------------------------------------------


def test_committee_approval_submit_permissions(
    record_in_enrolled_community,
    uploader,
    ep_referee_group,
    ep_request_payload,
    committee_enrolled_community,
    app,
    db,
):
    """Only community managers/owners of enrolled communities can submit."""
    request_type = current_request_type_registry.lookup("committee-approval")

    # Plain uploader (reader, not manager) — must be denied.
    with pytest.raises(PermissionDeniedError):
        current_requests_service.create(
            identity=uploader.identity,
            data=ep_request_payload,
            request_type=request_type,
            receiver={"group": EP_GROUP_NAME},
            topic={"record": record_in_enrolled_community.id},
        )

    # Simulate the uploader being a community manager by injecting the need
    # directly into the identity. members.add is groups-only; user membership
    # goes through invite→accept which is out of scope for this permission test.

    community_id = str(committee_enrolled_community.id)
    uploader.identity.provides.add(CommunityRoleNeed(community_id, "manager"))

    # Now as manager the uploader must be allowed.
    request = current_requests_service.create(
        identity=uploader.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )
    assert request.data["status"] == "submitted"


def test_committee_approval_submit_rejects_other_receiver_group(
    record_in_enrolled_community,
    community_manager,
    ep_referee_group,
    ep_request_payload,
    app,
    db,
):
    """A request sent to any group but the enrollment's referee group is refused."""
    ds = app.extensions["invenio-accounts"].datastore
    ds.create_role(id="not-the-referees", name="not-the-referees")
    db.session.commit()

    with pytest.raises(ValidationError, match="referee group"):
        current_requests_service.create(
            identity=community_manager.identity,
            data=ep_request_payload,
            request_type=current_request_type_registry.lookup("committee-approval"),
            receiver={"group": "not-the-referees"},
            topic={"record": record_in_enrolled_community.id},
        )


# ---------------------------------------------------------------------------
# Permissions: who can read an EP approval request
# ---------------------------------------------------------------------------


@pytest.fixture()
def community_user(UserFixture, committee_enrolled_community, app, db):
    """Factory for users with a given role in the EP-enrolled community."""

    def _create(role, email):
        u = UserFixture(
            email=email,
            password="password",
            preferences={
                "visibility": "public",
                "email_visibility": "restricted",
                "notifications": {"enabled": True},
            },
            active=True,
            confirmed=True,
        )
        u.create(app, db)
        UserAggregate.index.refresh()
        u.identity.provides.add(
            CommunityRoleNeed(str(committee_enrolled_community.id), role)
        )
        return u

    return _create


@pytest.fixture()
def submitted_request(
    record_in_enrolled_community,
    community_manager,
    ep_referee_group,
    ep_request_payload,
):
    """An EP approval request submitted by ``community_manager``."""
    return current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=current_request_type_registry.lookup("committee-approval"),
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )


def test_committee_approval_request_readable_by_submitter(
    submitted_request, community_manager, app, db
):
    """The manager who submitted the request can read it."""
    read = current_requests_service.read(
        community_manager.identity, submitted_request.id
    )
    assert read.id == submitted_request.id


@pytest.mark.parametrize(
    ("role", "can_read"),
    [
        ("owner", True),
        ("manager", True),
        ("curator", False),
        ("reader", False),
    ],
)
def test_committee_approval_request_readable_by_community_role(
    submitted_request, community_user, role, can_read, app, db
):
    """Community owners and manager can read the request, other members cannot."""
    other = community_user(role, f"community-{role}@inveniosoftware.org")

    if can_read:
        read = current_requests_service.read(other.identity, submitted_request.id)
        assert read.id == submitted_request.id
    else:
        with pytest.raises(PermissionDeniedError):
            current_requests_service.read(other.identity, submitted_request.id)


@pytest.mark.parametrize(
    ("role", "can_cancel"),
    [
        ("owner", True),
        ("manager", True),
        ("curator", False),
        ("reader", False),
    ],
)
def test_committee_approval_request_cancel_by_community_role(
    submitted_request, community_user, role, can_cancel, app, db
):
    """Community managers and owners can cancel the request, other members cannot."""
    other = community_user(role, f"community-{role}@inveniosoftware.org")

    if can_cancel:
        cancelled = current_requests_service.execute_action(
            other.identity, submitted_request.id, "cancel"
        )
        assert cancelled.data["status"] == "cancelled"
    else:
        with pytest.raises(PermissionDeniedError):
            current_requests_service.execute_action(
                other.identity, submitted_request.id, "cancel"
            )


def test_committee_approval_request_cancel_by_submitter(
    submitted_request, community_manager, app, db
):
    """The manager who submitted the request can still cancel it."""
    cancelled = current_requests_service.execute_action(
        community_manager.identity, submitted_request.id, "cancel"
    )
    assert cancelled.data["status"] == "cancelled"


# ---------------------------------------------------------------------------
# Referee access grants — version scoping
# ---------------------------------------------------------------------------


def test_referee_grant_added_on_submit_removed_on_decline(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    app,
    db,
):
    """Submit adds a committee-review grant; decline removes it."""

    request_type = current_request_type_registry.lookup("committee-approval")

    expected_origin = committee_approval_grant_origin(
        record_in_enrolled_community.id, 1
    )

    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )

    # Grant must be present after submit.
    pid_obj = PersistentIdentifier.get("recid", record_in_enrolled_community.id)
    rec = RDMRecord.get_record(pid_obj.object_uuid)
    grants = [
        g
        for g in rec.parent.access.grants
        if g.permission == COMMITTEE_APPROVAL_GRANT_PERMISSION
        and g.origin == expected_origin
    ]
    assert len(grants) == 1
    assert grants[0].subject_id == EP_GROUP_NAME

    current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action="decline",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    # Grant must be removed after decline.
    rec = RDMRecord.get_record(pid_obj.object_uuid)
    remaining = [
        g
        for g in rec.parent.access.grants
        if g.permission == COMMITTEE_APPROVAL_GRANT_PERMISSION
        and g.origin == expected_origin
    ]
    assert remaining == []


def test_referee_grant_retained_after_accept(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    app,
    db,
):
    """Accept keeps the grant so referees retain permanent access to the approved version."""

    request_type = current_request_type_registry.lookup("committee-approval")

    expected_origin = committee_approval_grant_origin(
        record_in_enrolled_community.id, 1
    )

    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": record_in_enrolled_community.id},
    )
    current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action="accept",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    pid_obj = PersistentIdentifier.get("recid", record_in_enrolled_community.id)
    rec = RDMRecord.get_record(pid_obj.object_uuid)
    grants = [
        g
        for g in rec.parent.access.grants
        if g.permission == COMMITTEE_APPROVAL_GRANT_PERMISSION
        and g.origin == expected_origin
    ]
    assert len(grants) == 1


def test_referee_grant_scoped_to_submitted_version(
    record_in_enrolled_community,
    community_manager,
    ep_referee,
    ep_request_payload,
    app,
    db,
):
    """Referee can read the submitted version but not a new version created afterwards."""

    request_type = current_request_type_registry.lookup("committee-approval")
    service = current_rdm_records.records_service

    # Create v2.
    v2_draft = service.new_version(system_identity, id_=record_in_enrolled_community.id)
    v2 = service.publish(system_identity, id_=v2_draft.id)

    # Submit and accept the request for v2.
    request = current_requests_service.create(
        identity=community_manager.identity,
        data=ep_request_payload,
        request_type=request_type,
        receiver={"group": EP_GROUP_NAME},
        topic={"record": v2.id},
    )
    current_requests_service.execute_action(
        identity=ep_referee.identity,
        id_=request.id,
        action="accept",
        data={"payload": {"content": "<p>.</p>", "format": "html"}},
    )

    # Referee CAN read the submitted version (v2).
    service.read(identity=ep_referee.identity, id_=v2.id)

    # Referee CANNOT read v1 — it predates the submitted version.
    with pytest.raises(RecordPermissionDeniedError):
        service.read(identity=ep_referee.identity, id_=record_in_enrolled_community.id)

    # Create v3 after acceptance.
    v3_draft = service.new_version(system_identity, id_=record_in_enrolled_community.id)
    v3 = service.publish(system_identity, id_=v3_draft.id)

    # Referee CAN read v3 — newer versions inherit access from the grant.
    service.read(identity=ep_referee.identity, id_=v3.id)

    # Create v4.
    v4_draft = service.new_version(system_identity, id_=record_in_enrolled_community.id)
    v4 = service.publish(system_identity, id_=v4_draft.id)

    # Referee CAN read v4 — grant covers all versions >= submitted version index.
    service.read(identity=ep_referee.identity, id_=v4.id)


# ---------------------------------------------------------------------------
# CommitteeApprovalComponent — apprn identifier guard
# ---------------------------------------------------------------------------


def test_apprn_identifier_cannot_be_manually_changed(
    minimal_restricted_record, uploader, app, db
):
    """apprn identifiers are system-managed; add/modify/remove all raise an error.

    Covers three paths:
    - Non-system user tries to add or remove apprn → _validate_identifier_changes.
    - System user tries to place apprn on a record with no committee_approval
      → _regenerate_apprn_identifier else-branch.
    """
    service = current_rdm_records.records_service
    report_number = f"CERN-EP-{YEAR}-001"

    # --- Record A: has committee_approval + apprn set by system ---
    draft_a = service.create(uploader.identity, minimal_restricted_record)
    record_a = service.publish(uploader.identity, id_=draft_a.id)

    pid_obj = PersistentIdentifier.get("recid", record_a.id)
    rec_obj = RDMRecord.get_record(pid_obj.object_uuid)
    pf = rec_obj.parent.get("permission_flags") or {}
    pf["committee_approval"] = {
        "reportnumber": [report_number],
        "source_internal_version": record_a.id,
    }
    rec_obj.parent["permission_flags"] = pf
    rec_obj.parent.commit()
    db.session.commit()

    sys_draft = service.edit(system_identity, id_=record_a.id)
    record_a = service.publish(system_identity, id_=sys_draft.id)

    # Open a draft and read it back as the uploader so restricted fields
    # (e.g. internal_notes) are stripped before we pass data back to update_draft.
    service.edit(system_identity, id_=record_a.id)
    draft_data = service.read_draft(uploader.identity, id_=record_a.id).data
    identifiers_without_apprn = [
        i
        for i in draft_data["metadata"].get("identifiers", [])
        if i.get("scheme") != "apprn"
    ]

    # Non-system: remove apprn → rejected.
    with pytest.raises(ValidationErrorWithMessageAsList):
        service.update_draft(
            uploader.identity,
            id_=record_a.id,
            data={
                **draft_data,
                "metadata": {
                    **draft_data["metadata"],
                    "identifiers": identifiers_without_apprn,
                },
            },
        )

    # Non-system: add a different apprn → rejected.
    with pytest.raises(ValidationErrorWithMessageAsList):
        service.update_draft(
            uploader.identity,
            id_=record_a.id,
            data={
                **draft_data,
                "metadata": {
                    **draft_data["metadata"],
                    "identifiers": identifiers_without_apprn
                    + [{"scheme": "apprn", "identifier": "CERN-EP-2099-999"}],
                },
            },
        )

    # --- Record B: no committee_approval; system tries to add apprn ---
    draft_b = service.create(uploader.identity, minimal_restricted_record)
    record_b = service.publish(uploader.identity, id_=draft_b.id)
    sys_draft_b = service.edit(system_identity, id_=record_b.id)
    draft_b_data = sys_draft_b.data

    with pytest.raises(ValidationErrorWithMessageAsList):
        service.update_draft(
            system_identity,
            id_=sys_draft_b.id,
            data={
                **draft_b_data,
                "metadata": {
                    **draft_b_data["metadata"],
                    "identifiers": draft_b_data["metadata"].get("identifiers", [])
                    + [{"scheme": "apprn", "identifier": report_number}],
                },
            },
        )
