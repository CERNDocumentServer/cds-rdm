# -*- coding: utf-8 -*-
#
# Copyright (C) 2025 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it
# under the terms of the GPL-2.0 License; see LICENSE file for more details.

"""Configuration."""

from invenio_i18n import lazy_gettext as _
from invenio_records_resources.services.records.facets import TermsFacet

# Not working yet
CLC_SYNC_FACETS = {
    "status": {
        "facet": TermsFacet(
            field="status",
            title=_("Status"),
        ),
        "ui": {
            "field": "status",
        },
    },
}
"""Facets/aggregations for CLC user sync results."""

CLC_SYNC_DEFAULT_QUEUE = None
"""Default Celery queue."""

CLC_SYNC_SORT_OPTIONS = {
    "created": dict(
        title=_("Created"),
        fields=["created"],
    ),
    "status": dict(
        title=_("Status"),
        fields=["status"],
    ),
}
"""Definitions of available CLC user sync sort options. """

CLC_SYNC_SEARCH = {
    "facets": ["status"],
    "sort": ["created", "status"],
}
"""CLC user sync search configuration."""

COMMITTEE_APPROVAL_ENROLLMENTS_SORT_OPTIONS = {
    "created": dict(title=_("Created"), fields=["created"]),
    "label": dict(title=_("Label"), fields=["label"]),
    "referee_group": dict(title=_("Referee group"), fields=["referee_group"]),
    "report_number_prefix": dict(title=_("Prefix"), fields=["report_number_prefix"]),
}
"""Sort options for the approval communities admin list."""

COMMITTEE_APPROVAL_ENROLLMENTS_FACETS = {
    "read_only": {
        "facet": TermsFacet(field="read_only", label=_("Read only")),
        "ui": {"field": "read_only"},
    },
}
"""Facets for the committee approval admin list (computed in SQL)."""

COMMITTEE_APPROVAL_ENROLLMENTS_SEARCH = {
    "facets": ["read_only"],
    "sort": ["created", "label", "referee_group", "report_number_prefix"],
}
"""Search configuration for the approval communities admin list."""

CLC_SYNC_ALLOWED_RESOURCE_TYPES = [
    "publication",
]
"""Allowed resource types for CLC user sync."""

CLC_URL_SYNC = "CHANGE_ME"
"""URL for the CLC endpoint."""

CDS_SEASONAL_THEME = None
"""Seasonal theme of the top bar, or ``None`` for the default look.

Supported values: ``"christmas"`` (snow animation and hat logo in the top bar).
"""

CDS_ILS_IMPORTER_API_KEY = "CHANGE_ME"
"""API key for the CLC importer. This is a placeholder and should be replaced with a real key."""

CDS_COMMUNITIES_REQUIRING_NEW_RECORD_VERSION_REVIEW = []
"""
A list of the UUIDs of communities in which new versions of records will require a community
submission review. For communities not in this list, records will only need a review for their
first version (if the community settings require it).

This only applies to records where the specified community is their parent's default community.
"""

CDS_HARVESTER_USER_EMAIL = None
"""Email of the INSPIRE harvester service user."""

CDS_HARVESTER_SANDBOX_ALLOW_CREATE_PROD_MISSING_RECORDS = False
"""Sandbox only: create a record that already exists on prod but is missing here.

Needs ``CDS_ENVIRONMENT_NAME == "sandbox"``. When both are set we:
1. allow create even if the entry has a CDS DOI
2. ask prod for the parent and version ids from the INSPIRE CDSRDM value
3. create the sandbox record with those same ids
"""

CDS_HARVESTER_PROD_API_URL = "https://repository.cern"
"""Prod base URL used to resolve a CDSRDM id into parent.id and version id."""

CDS_HARVESTER_INSPIRE_API_URL = "https://inspirehep.net/api/literature"
"""Base URL for the INSPIRE literature search API used by the harvester reader."""

CDS_CERN_ARCHIVES_BASE_URL = "https://archives.cern.ch/index.php/"
"""Base URL for CERN Archives (AtoM) links.

Not the final URL — ``archive_link_render`` appends the archive id.
"""

CDS_DOI_PUBLISHER = "CERN"
"""Publisher required for records with a CDS-managed (DataCite) DOI."""

CDS_EP_REPORTNUMBER_ALLOCATOR_URL = None
"""URL of the legacy EP report-number allocation endpoint.

Global switch for the committee-approval workflow. When set, any community whose
report-number ``prefix`` contains ``CERN-EP`` reserves its number from this
(authoritative) legacy counter instead of scanning the local ``apprn`` pidstore,
so legacy submissions and cds-rdm share one serialized counter and never emit
duplicate numbers. Leave unset to keep the local-scan behaviour for all series. Requires
``CDS_EP_REPORTNUMBER_ALLOCATOR_TOKEN``.
"""

CDS_EP_REPORTNUMBER_ALLOCATOR_TOKEN = None
"""Bearer token for ``CDS_EP_REPORTNUMBER_ALLOCATOR_URL``.

Must match ``CFG_EP_REPORTNUMBER_ALLOCATION_TOKEN`` on the legacy side. Required
whenever the allocator URL is in use; if it is unset while the URL is set,
accepting a ``CERN-EP`` request fails fast rather than minting a (possibly
duplicate) local number.
"""

REQUESTS_DECLINE_COMMENT_REQUIRED = True
"""Require a comment when declining requests."""
