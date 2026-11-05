# -*- coding: utf-8 -*-
#
# This file is part of Invenio.
# Copyright (C) 2026 CERN.
#
# Invenio is free software; you can redistribute it and/or modify it
# under the terms of the GPL-2.0 License; see LICENSE file for more details.

"""Committee Approval notification builders."""

from __future__ import annotations

from typing import ClassVar

from flask_principal import Identity
from invenio_notifications.models import Notification
from invenio_notifications.registry import EntityResolverRegistry
from invenio_notifications.services.builders import NotificationBuilder
from invenio_notifications.services.filters import RecipientFilter
from invenio_notifications.services.generators import (
    ContextGenerator,
    EntityResolve,
    RecipientGenerator,
    UserEmailBackend,
)
from invenio_notifications.services.uow import NotificationOp
from invenio_records_resources.services.uow import UnitOfWork
from invenio_requests.customizations.event_types import CommentEventType
from invenio_requests.records.api import Request, RequestEvent
from invenio_users_resources.notifications.filters import UserPreferencesRecipientFilter
from invenio_users_resources.notifications.generators import UserRecipient

from .generators import (
    EPWorkflowCommunityMembersRecipient,
    GroupEmailRecipientGenerator,
)


class CommitteeApprovalActionNotificationOp(NotificationOp):
    """Notification op that adds the comment left with an accept/decline.

    ``RequestsService.execute_action`` runs the action first and only then
    creates the comment event (from ``data.payload.content``) in the same unit
    of work, so the action itself never sees the comment. After commit, we look
    for that comment among the operations registered after this one and put its
    content in ``notification.context["message"]``.
    """

    def __init__(self, notification: Notification, request: Request) -> None:
        """Initialise with the notification and the request it is about."""
        super().__init__(notification)
        self._request_id = str(request.id)

    def _action_comment(self, uow: UnitOfWork) -> str | None:
        """Return the content of the comment created with the action, if any."""
        ops = uow._operations
        start = ops.index(self) + 1 if self in ops else 0
        for op in ops[start:]:
            event = getattr(op, "_record", None)
            if (
                isinstance(event, RequestEvent)
                and event.request_id == self._request_id
                and getattr(event.type, "type_id", None) == CommentEventType.type_id
            ):
                content = (event.get("payload") or {}).get("content")
                if content:
                    return content
        return None

    def on_post_commit(self, uow: UnitOfWork) -> None:
        """Attach the action comment, then dispatch the notification."""
        message = self._action_comment(uow)
        if message:
            self._notification.context["message"] = message
        super().on_post_commit(uow)


class CommitteeApprovalNotificationBuilder(NotificationBuilder):
    """Base notification builder for committee approval request actions."""

    type: ClassVar[str] = "committee-approval-request"

    context: ClassVar[list[ContextGenerator]] = [
        EntityResolve(key="request"),
        EntityResolve(key="request.topic"),
        EntityResolve(key="request.receiver"),
        # request.created_by and executing_user are intentionally omitted:
        # when the action is performed by system_identity there is no resolvable
        # user record, which causes a PermissionDeniedError in the users service.
    ]

    recipients: ClassVar[list[RecipientGenerator]] = []

    recipient_filters: ClassVar[list[RecipientFilter]] = [
        UserPreferencesRecipientFilter(),
    ]

    recipient_backends: ClassVar[list[UserEmailBackend]] = [
        UserEmailBackend(),
    ]

    @classmethod
    def build(cls, identity: Identity, request: Request) -> Notification:
        """Build notification."""
        return Notification(
            type=cls.type,
            context={
                "executing_user": EntityResolverRegistry.reference_identity(identity),
                "request": EntityResolverRegistry.reference_entity(request),
            },
        )


class CommitteeApprovalSubmitNotificationBuilder(CommitteeApprovalNotificationBuilder):
    """Notify the committee referee group when a request is submitted."""

    type: ClassVar[str] = f"{CommitteeApprovalNotificationBuilder.type}.submit"
    # created_by omitted: submit can be triggered by system_identity which has
    # no resolvable user record.
    recipients: ClassVar[list[RecipientGenerator]] = [
        GroupEmailRecipientGenerator("request.receiver"),
    ]


class CommitteeApprovalAcceptNotificationBuilder(CommitteeApprovalNotificationBuilder):
    """Notify the submitter and the community managers/owners when accepted."""

    type: ClassVar[str] = f"{CommitteeApprovalNotificationBuilder.type}.accept"
    context: ClassVar[list[ContextGenerator]] = [
        *CommitteeApprovalNotificationBuilder.context,
        EntityResolve(key="request.created_by"),
    ]
    recipients: ClassVar[list[RecipientGenerator]] = [
        UserRecipient("request.created_by"),
        EPWorkflowCommunityMembersRecipient("request.topic"),
    ]


class CommitteeApprovalDeclineNotificationBuilder(CommitteeApprovalNotificationBuilder):
    """Notify the submitter and the community managers/owners when declined."""

    type: ClassVar[str] = f"{CommitteeApprovalNotificationBuilder.type}.decline"
    context: ClassVar[list[ContextGenerator]] = [
        *CommitteeApprovalNotificationBuilder.context,
        EntityResolve(key="request.created_by"),
    ]
    recipients: ClassVar[list[RecipientGenerator]] = [
        UserRecipient("request.created_by"),
        EPWorkflowCommunityMembersRecipient("request.topic"),
    ]


class CommitteeApprovalRefereeAcceptNotificationBuilder(
    CommitteeApprovalNotificationBuilder
):
    """Notify the referee e-group when a request is accepted.

    Separate from :class:`CommitteeApprovalAcceptNotificationBuilder` so the
    referees get their own template.
    """

    type: ClassVar[str] = f"{CommitteeApprovalAcceptNotificationBuilder.type}.referees"
    recipients: ClassVar[list[RecipientGenerator]] = [
        GroupEmailRecipientGenerator("request.receiver"),
    ]


class CommitteeApprovalRefereeDeclineNotificationBuilder(
    CommitteeApprovalNotificationBuilder
):
    """Notify the referee e-group when a request is declined.

    Separate from :class:`CommitteeApprovalDeclineNotificationBuilder` so the
    referees get their own template (without the record link, as their access
    to the record is revoked on decline).
    """

    type: ClassVar[str] = f"{CommitteeApprovalDeclineNotificationBuilder.type}.referees"
    recipients: ClassVar[list[RecipientGenerator]] = [
        GroupEmailRecipientGenerator("request.receiver"),
    ]
