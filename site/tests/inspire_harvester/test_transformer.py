# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the GPL-2.0 License; see LICENSE file for more details.

"""INSPIRE harvester transformer tests."""
from unittest.mock import Mock, patch

import pytest
from edtf.parser.grammar import ParseException

from cds_rdm.committee_approval_enrollments.models import CommitteeApprovalEnrollment
from cds_rdm.inspire_harvester.logger import Logger
from cds_rdm.inspire_harvester.transform.context import MetadataSerializationContext
from cds_rdm.inspire_harvester.transform.mappers.article import ArticleFilesMapper
from cds_rdm.inspire_harvester.transform.mappers.basic_metadata import (
    AdditionalDescriptionsMapper,
    AdditionalTitlesMapper,
    CopyrightMapper,
    DescriptionMapper,
    LanguagesMapper,
    PublicationDateMapper,
    PublisherMapper,
    ResourceTypeMapper,
    SubjectsMapper,
    TitleMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.contributors import (
    AuthorsMapper,
    ContributorsMapper,
    CreatibutorsMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.custom_fields import ImprintMapper
from cds_rdm.inspire_harvester.transform.mappers.files import FilesMapper
from cds_rdm.inspire_harvester.transform.mappers.funding import FundingMapper
from cds_rdm.inspire_harvester.transform.mappers.identifiers import (
    DOIMapper,
    IdentifiersMapper,
    RelatedIdentifiersMapper,
)
from cds_rdm.inspire_harvester.transform.resource_types import ResourceType
from cds_rdm.inspire_harvester.transform.splitter import InspireVersionSplitter
from cds_rdm.inspire_harvester.transform.transform_entry import Inspire2RDM


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.normalize_isbn")
def test_transform_related_identifiers(mock_normalize_isbn, running_app):
    """Test RelatedIdentifiersMapper."""
    mock_normalize_isbn.return_value = "978-0-123456-78-9"

    src_metadata = {
        "persistent_identifiers": [
            {"schema": "arXiv", "value": "1234.5678"},
            {"schema": "URN", "value": "urn:nbn:de:hebis:77-25439"},
            {"schema": "ARK", "value": "ark_value"},
        ],
        "external_system_identifiers": [{"schema": "CDS", "value": "2633876"}],
        "isbns": [{"value": "978-0-123456-78-9"}],
        "arxiv_eprints": [{"value": "1234.5678"}],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = RelatedIdentifiersMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}
    result = mapper.map_value(src_record, ctx, logger)
    # Should include arXiv (deduplicated), INSPIRE ID, ISBN, URN , ark, (CDS should be in identifiers)
    assert len(result) == 5
    assert {
        "identifier": "arXiv:1234.5678",
        "scheme": "arxiv",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-other"},
    } in result
    assert {
        "identifier": "12345",
        "scheme": "inspire",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-other"},
    } in result
    assert {
        "identifier": "978-0-123456-78-9",
        "scheme": "isbn",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-book"},
    } in result
    assert {
        "identifier": "urn:nbn:de:hebis:77-25439",
        "scheme": "urn",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-other"},
    } in result


def test_transform_related_identifiers_coerces_http_prefixed_urn(running_app):
    """INSPIRE#1714668-style URNs with an http(s) prefix are corrected."""
    # Real INSPIRE value that previously failed CDS validation:
    # metadata.related_identifiers.N.identifier: Invalid URN identifier.
    raw = "http://nbnurn:nbn:de:bvb:91-diss-20170808-1368097-1-4"
    src_record = {
        "metadata": {
            "persistent_identifiers": [{"schema": "URN", "value": raw}],
        },
        "created": "2023-01-01",
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="1714668"
    )
    logger = Logger(inspire_id="1714668")

    result = RelatedIdentifiersMapper().map_value(src_record, ctx, logger)

    assert {
        "identifier": "urn:nbn:de:bvb:91-diss-20170808-1368097-1-4",
        "scheme": "urn",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-other"},
    } in result
    assert not any("Invalid URN" in error for error in ctx.errors)


def test_transform_related_identifiers_skips_invalid_urn(running_app):
    """Uncorrectable URNs are omitted and reported as transformation errors."""
    raw = "http://example.com/not-a-urn"
    src_record = {
        "metadata": {
            "persistent_identifiers": [{"schema": "URN", "value": raw}],
        },
        "created": "2023-01-01",
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")

    result = RelatedIdentifiersMapper().map_value(src_record, ctx, logger)

    assert all(item.get("scheme") != "urn" for item in result)
    assert f"Invalid URN. | details: value={raw}" in ctx.errors


def test_transform_related_identifiers_maps_inspire_urls(running_app):
    """INSPIRE metadata.urls become related identifiers with scheme url."""
    src_record = {
        "metadata": {
            "urls": [
                {
                    "value": (
                        "https://tesidottorato.depositolegale.it/"
                        "handle/20.500.14242/121964"
                    )
                },
                {"value": "https://iris.unife.it/handle/11392/2549512"},
                {"value": "not-a-url"},
                {"value": ""},
                {},
            ],
        },
        "created": "2023-01-01",
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.THESIS, inspire_id="2808071"
    )
    logger = Logger(inspire_id="2808071")

    result = RelatedIdentifiersMapper().map_value(src_record, ctx, logger)

    assert {
        "scheme": "url",
        "identifier": (
            "https://tesidottorato.depositolegale.it/handle/20.500.14242/121964"
        ),
        "relation_type": {"id": "references"},
        "resource_type": {"id": "publication-dissertation"},
    } in result
    assert {
        "scheme": "url",
        "identifier": "https://iris.unife.it/handle/11392/2549512",
        "relation_type": {"id": "references"},
        "resource_type": {"id": "publication-dissertation"},
    } in result
    assert not any(item.get("identifier") == "not-a-url" for item in result)
    assert "Invalid URL. | details: value=not-a-url" in ctx.errors


def test_transform_related_identifiers_dedupes_urls(running_app):
    """Duplicate INSPIRE urls are mapped once."""
    url = "https://example.org/thesis"
    src_record = {
        "metadata": {"urls": [{"value": url}, {"value": url}]},
        "created": "2023-01-01",
    }
    ctx = MetadataSerializationContext(resource_type=ResourceType.OTHER, inspire_id="1")
    logger = Logger(inspire_id="1")

    result = RelatedIdentifiersMapper().map_value(src_record, ctx, logger)

    url_items = [item for item in result if item.get("scheme") == "url"]
    assert url_items == [
        {
            "scheme": "url",
            "identifier": url,
            "relation_type": {"id": "references"},
            "resource_type": {"id": "publication-other"},
        }
    ]


def test_transform_identifiers(running_app):
    """Test IdentifiersMapper."""
    src_metadata = {
        "persistent_identifiers": [{"schema": "arXiv", "value": "1234.5678"}],
        "external_system_identifiers": [{"schema": "CDS", "value": "2633876"}],
        "isbns": [{"value": "978-0-123456-78-9"}],
        "arxiv_eprints": [{"value": "1234.5678"}],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = IdentifiersMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert len(result) == 1
    assert {"identifier": "2633876", "scheme": "cds"} in result


def test_transform_funding_funder_and_award():
    """Map funding_info to vocabulary funder and award ids."""
    from cds_rdm.inspire_harvester.transform.mappers.funding import FundingMapper

    src_metadata = {
        "funding_info": [
            {
                "agency": "Agence Nationale de la Recherche",
                "grant_number": "755021",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with (
        patch.object(FundingMapper, "_resolve_funder", return_value="00rbzpz17"),
        patch.object(
            FundingMapper,
            "_resolve_award",
            return_value=("00rbzpz17::755021", {"funder": {"id": "00rbzpz17"}}),
        ),
    ):
        result = mapper.map_value(src_record, ctx, logger)

    assert result == [
        {
            "funder": {"id": "00rbzpz17"},
            "award": {"id": "00rbzpz17::755021"},
        }
    ]
    assert not ctx.errors


def test_transform_funding_funder_only():
    """Map funding_info with agency only when no grant number is present."""
    src_metadata = {"funding_info": [{"agency": "Agence Nationale de la Recherche"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with patch.object(FundingMapper, "_resolve_funder", return_value="00rbzpz17"):
        result = mapper.map_value(src_record, ctx, logger)

    assert result == [{"funder": {"id": "00rbzpz17"}}]
    assert not ctx.errors


def test_transform_funding_custom_funder_warning():
    """Add a custom funder by name when agency is not in the vocabulary."""

    src_metadata = {"funding_info": [{"agency": "Funding Agency X "}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with (
        patch.object(FundingMapper, "_resolve_funder", return_value=None),
        patch.object(logger, "warning") as mock_warning,
    ):
        result = mapper.map_value(src_record, ctx, logger)

    assert result == [{"funder": {"name": "Funding Agency X"}}]
    assert not ctx.errors
    mock_warning.assert_called_once()
    assert "Funder not found in vocabulary" in mock_warning.call_args[0][0]


def test_transform_funding_custom_funder_with_award():
    """Keep the resolved award next to a custom funder."""
    from cds_rdm.inspire_harvester.transform.mappers.funding import FundingMapper

    src_metadata = {
        "funding_info": [{"agency": "Unknown Agency", "grant_number": "123"}]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with (
        patch.object(FundingMapper, "_resolve_funder", return_value=None),
        patch.object(
            FundingMapper, "_resolve_award", return_value=("award-1", {"id": "award-1"})
        ),
        patch.object(logger, "warning"),
    ):
        result = mapper.map_value(src_record, ctx, logger)

    assert result == [
        {"funder": {"name": "Unknown Agency"}, "award": {"id": "award-1"}}
    ]
    assert not ctx.errors


def test_transform_funding_missing_funder_and_agency_errors():
    """Raise curator error when there is no funder id nor agency name."""

    src_metadata = {"funding_info": [{"agency": "  "}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with patch.object(FundingMapper, "_resolve_funder", return_value=None):
        result = mapper.map_value(src_record, ctx, logger)

    assert result is None
    assert len(ctx.errors) == 1
    assert "missing resolvable funder id or name" in ctx.errors[0]


def test_transform_funding_missing_award_errors():
    """Raise curator error when grant number cannot be resolved to an award id."""

    src_metadata = {
        "funding_info": [
            {
                "agency": "Agence Nationale de la Recherche",
                "grant_number": "does-not-exist-999",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FundingMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with (
        patch.object(FundingMapper, "_resolve_funder", return_value="00rbzpz17"),
        patch.object(FundingMapper, "_resolve_award", return_value=(None, None)),
    ):
        result = mapper.map_value(src_record, ctx, logger)

    assert result is None
    assert len(ctx.errors) == 1
    assert "Award not found in vocabulary" in ctx.errors[0]


def test_transform_report_numbers_as_identifiers(running_app, monkeypatch):
    """CERN- report numbers go to identifiers; EP prefixes use apprn."""
    monkeypatch.setattr(
        CommitteeApprovalEnrollment,
        "get_report_number_prefixes",
        classmethod(lambda cls: {"CERN-EP"}),
    )
    src_metadata = {
        "report_numbers": [
            {"value": "CERN-EP-2026-001"},
            {"value": "CERN-EP-DRAFT-2026-001"},
            {"value": "CERN-THESIS-2010-364"},
            {"value": "DESY-24-001"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")

    identifiers = IdentifiersMapper().map_value(
        {"metadata": src_metadata, "created": "2023-01-01"}, ctx, logger
    )
    related = RelatedIdentifiersMapper().map_value(
        {"metadata": src_metadata, "created": "2023-01-01"}, ctx, logger
    )

    assert {"identifier": "CERN-EP-2026-001", "scheme": "apprn"} in identifiers
    assert {"identifier": "CERN-EP-DRAFT-2026-001", "scheme": "cdsrn"} in identifiers
    assert {"identifier": "CERN-THESIS-2010-364", "scheme": "cdsrn"} in identifiers
    assert not any(
        i.get("scheme") == "cdsrn" and i.get("identifier") == "CERN-EP-2026-001"
        for i in identifiers
    )
    assert any(
        i.get("scheme") == "cdsrn" and i.get("identifier") == "DESY-24-001"
        for i in related
    )
    assert not any(i.get("identifier") == "CERN-EP-2026-001" for i in related)
    assert not any(i.get("identifier") == "CERN-THESIS-2010-364" for i in related)


def test_matcher_includes_approval_report_number(running_app):
    """Matcher searches by apprn as well as cdsrn."""
    from cds_rdm.inspire_harvester.load.matcher import (
        ApprovalReportNumberMatchFilter,
        RecordMatcher,
        RelatedReportNumberMatchFilter,
        ReportNumberMatchFilter,
    )

    entry = {
        "pids": {},
        "metadata": {
            "identifiers": [
                {"scheme": "cdsrn", "identifier": "CERN-THESIS-2010-364"},
                {"scheme": "apprn", "identifier": "CERN-EP-2026-001"},
            ],
            "related_identifiers": [
                {"scheme": "cdsrn", "identifier": "DESY-24-001"},
                {"scheme": "inspire", "identifier": "12345"},
            ],
        },
    }
    candidates = RecordMatcher()._build_filter_priority(entry, "12345", None)
    by_type = {type(c): c for c in candidates if c.values}

    assert by_type[ReportNumberMatchFilter].values == ["CERN-THESIS-2010-364"]
    assert by_type[RelatedReportNumberMatchFilter].values == ["DESY-24-001"]
    assert by_type[ApprovalReportNumberMatchFilter].values == ["CERN-EP-2026-001"]
    assert any(
        q.to_dict() == {"term": {"metadata.identifiers.scheme": "apprn"}}
        for q in by_type[ApprovalReportNumberMatchFilter].query
    )
    assert any(
        q.to_dict()
        == {
            "term": {"metadata.related_identifiers.relation_type.id": "isvariantformof"}
        }
        for q in by_type[RelatedReportNumberMatchFilter].query
    )

    valued = [type(c) for c in candidates if c.values]
    assert valued.index(ApprovalReportNumberMatchFilter) < valued.index(
        RelatedReportNumberMatchFilter
    )


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_valid_external(mock_is_doi, running_app):
    """Test DOIMapper with valid external DOI."""
    mock_is_doi.return_value = True

    src_metadata = {"dois": [{"value": "10.5281/zenodo.12345"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result["doi"]["identifier"] == "10.5281/zenodo.12345"
    assert result["doi"]["provider"] == "external"


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_valid_datacite(mock_is_doi, running_app):
    """Test DOIMapper with valid DataCite DOI."""
    mock_is_doi.return_value = True
    src_metadata = {"dois": [{"value": "10.17181/405kf-bmq61"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result["doi"]["identifier"] == "10.17181/405kf-bmq61"
    assert result["doi"]["provider"] == "datacite"


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_valid_external_second(mock_is_doi, running_app):
    """Test DOIMapper with valid external DOI."""
    mock_is_doi.return_value = True

    src_metadata = {"dois": [{"value": "10.1000/test"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result["doi"]["identifier"] == "10.1000/test"
    assert result["doi"]["provider"] == "external"


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_invalid(mock_is_doi, running_app):
    """Test DOIMapper with invalid DOI."""
    mock_is_doi.return_value = False

    src_metadata = {"dois": [{"value": "invalid_doi"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result is None
    assert len(ctx.errors) == 1


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_multiple(mock_is_doi, running_app):
    """First non-CDS DOI is main; remaining DOIs become related with a warning."""
    mock_is_doi.return_value = True
    src_metadata = {
        "dois": [
            {"value": "10.1000/test1"},
            {"value": "10.1000/test2"},
            {"value": "10.1000/test1"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with patch.object(logger, "warning") as mock_warning:
        result = mapper.map_value(src_record, ctx, logger)

    assert result["doi"]["identifier"] == "10.1000/test1"
    assert result["doi"]["provider"] == "external"
    assert ctx.extra_related_dois == ["10.1000/test2"]
    assert not ctx.errors
    mock_warning.assert_called_once()
    assert "Multiple DOIs found" in mock_warning.call_args[0][0]


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_cds_with_external(mock_is_doi, running_app):
    """CDS DOI becomes main PID; other DOIs go to related identifiers without warning."""
    mock_is_doi.return_value = True
    src_metadata = {
        "dois": [
            {"value": "10.1000/external"},
            {"value": "10.17181/cds-doi"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DOIMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    with patch.object(logger, "warning") as mock_warning:
        result = mapper.map_value(src_record, ctx, logger)

    assert result["doi"]["identifier"] == "10.17181/cds-doi"
    assert result["doi"]["provider"] == "datacite"
    assert ctx.extra_related_dois == ["10.1000/external"]
    assert not ctx.errors
    mock_warning.assert_not_called()


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_related_identifiers_includes_extra_dois(mock_is_doi, running_app):
    """RelatedIdentifiersMapper appends DOIs queued by DOIMapper."""
    mock_is_doi.return_value = True
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    ctx.extra_related_dois.append("10.1000/external")
    logger = Logger(inspire_id="12345")
    mapper = RelatedIdentifiersMapper()
    src_record = {
        "metadata": {
            "dois": [{"value": "10.1000/test1"}, {"value": "10.1000/external"}]
        },
        "created": "2023-01-01",
    }

    result = mapper.map_value(src_record, ctx, logger)

    assert {
        "identifier": "10.1000/external",
        "scheme": "doi",
        "relation_type": {"id": "isvariantformof"},
        "resource_type": {"id": "publication-other"},
    } in result


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_related_identifiers_extra_dois_cds_main(mock_is_doi, running_app):
    """Extra DOIs use isversionof when a CDS DOI is present on the source."""
    mock_is_doi.return_value = True
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    ctx.extra_related_dois.append("10.1000/external")
    logger = Logger(inspire_id="12345")
    mapper = RelatedIdentifiersMapper()
    src_record = {
        "metadata": {
            "dois": [
                {"value": "10.1000/external"},
                {"value": "10.17181/cds-doi"},
            ]
        },
        "created": "2023-01-01",
    }

    result = mapper.map_value(src_record, ctx, logger)

    assert {
        "identifier": "10.1000/external",
        "scheme": "doi",
        "relation_type": {"id": "isversionof"},
        "resource_type": {"id": "publication-other"},
    } in result


def test_transform_imprint_editions_error(running_app):
    """Test ImprintMapper raises when editions are present."""
    src_metadata = {
        "imprints": [{"place": "Geneva"}],
        "editions": ["2nd ed."],
        "control_number": 12345,
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = ImprintMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result["place"] == "Geneva"
    assert "edition" not in result
    assert len(ctx.errors) == 1
    assert "Editions are not mapped." in ctx.errors[0]


def test_transform_imprint_multiple_editions_error(running_app):
    """Test ImprintMapper raises when multiple editions are present."""
    src_metadata = {
        "editions": ["1st ed.", "2nd ed."],
        "control_number": 12345,
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = ImprintMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert "edition" not in result
    assert len(ctx.errors) == 1
    assert "Editions are not mapped." in ctx.errors[0]


def test_transform_document_type_single(running_app):
    """Test ResourceTypeDetector with single type."""
    from cds_rdm.inspire_harvester.transform.resource_types import ResourceTypeDetector

    src_metadata = {"control_number": 12345, "document_type": ["thesis"]}
    logger = Logger(inspire_id="12345")
    detector = ResourceTypeDetector(inspire_id="12345", logger=logger)

    result, errors = detector.detect(src_metadata)

    assert result == ResourceType.THESIS
    assert len(errors) == 0


def test_transform_document_type_multiple(running_app):
    """Test ResourceTypeDetector with multiple types."""
    from cds_rdm.inspire_harvester.transform.resource_types import ResourceTypeDetector

    src_metadata = {
        "control_number": 12345,
        "document_type": ["thesis", "article"],
    }
    logger = Logger(inspire_id="12345")
    detector = ResourceTypeDetector(inspire_id="12345", logger=logger)

    result, errors = detector.detect(src_metadata)

    # found thesis - should take over (highest priority)
    assert result == ResourceType.THESIS
    assert len(errors) == 0


@patch("cds_rdm.inspire_harvester.transform.splitter.Logger")
def test_splitter_creates_one_version_for_duplicate_resource_types(mock_logger):
    """Test document types mapping to the same resource create one version."""
    record = {
        "id": "12345",
        "metadata": {
            "document_type": ["thesis", "report", "activity report"],
            "documents": [{"source": "arxiv"}, {"source": "publisher"}],
        },
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.THESIS, inspire_id="12345"
    )
    mapper = Mock(id="resource-type")
    mapper.apply.side_effect = lambda record, ctx, logger: {
        "metadata": {"resource_type": {"id": ctx.resource_type.value}}
    }
    policy = Mock()
    policy.build_for.return_value = [mapper]

    versions = InspireVersionSplitter(record, ctx, None, policy=policy).split()

    assert versions == [
        {"metadata": {"resource_type": {"id": ResourceType.REPORT.value}}}
    ]
    policy.build_for.assert_called_once_with(ResourceType.REPORT)


def test_transform_document_type_unmapped(running_app):
    """Test ResourceTypeDetector with unmapped type."""
    from cds_rdm.inspire_harvester.transform.resource_types import ResourceTypeDetector

    src_metadata = {"control_number": 12345, "document_type": ["unknown_type"]}
    logger = Logger(inspire_id="12345")
    detector = ResourceTypeDetector(inspire_id="12345", logger=logger)

    result, errors = detector.detect(src_metadata)

    assert result is None
    assert len(errors) == 1
    assert "No resource type mapping for document_type." in errors[0]


def test_transform_document_type_none(running_app):
    """Test ResourceTypeDetector with no document types."""
    from cds_rdm.inspire_harvester.transform.resource_types import ResourceTypeDetector

    src_metadata = {"control_number": 12345, "document_type": []}
    logger = Logger(inspire_id="12345")
    detector = ResourceTypeDetector(inspire_id="12345", logger=logger)

    result, errors = detector.detect(src_metadata)

    assert result is None
    assert len(errors) == 1
    assert "No document_type found" in errors[0]


def test_transform_titles_single_title(running_app):
    """Test TitleMapper and AdditionalTitlesMapper with single title."""
    src_metadata = {"titles": [{"title": "Main Title"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    title_mapper = TitleMapper()
    title = title_mapper.map_value(src_record, ctx, logger)

    additional_titles_mapper = AdditionalTitlesMapper()
    additional_titles = additional_titles_mapper.map_value(src_record, ctx, logger)

    assert title == "Main Title"
    assert additional_titles == []


def test_transform_titles_multiple_titles_with_subtitle(running_app):
    """Test TitleMapper and AdditionalTitlesMapper with multiple titles and subtitle."""
    src_metadata = {
        "titles": [
            {"title": "Main Title"},
            {"title": "Alternative Title"},
            {"title": "Title with Subtitle", "subtitle": "The Subtitle"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    title_mapper = TitleMapper()
    title = title_mapper.map_value(src_record, ctx, logger)

    additional_titles_mapper = AdditionalTitlesMapper()
    additional_titles = additional_titles_mapper.map_value(src_record, ctx, logger)

    assert title == "Main Title"
    assert len(additional_titles) == 3
    assert {
        "title": "Alternative Title",
        "type": {"id": "alternative-title"},
    } in additional_titles
    assert {
        "title": "Title with Subtitle",
        "type": {"id": "alternative-title"},
    } in additional_titles
    assert {
        "title": "The Subtitle",
        "type": {"id": "subtitle"},
    } in additional_titles


def test_transform_creators(running_app):
    """Test AuthorsMapper."""
    src_metadata = {
        "authors": [
            {
                "first_name": "John",
                "last_name": "Doe",
                "inspire_roles": ["author"],
            },
            {
                "first_name": "Jane",
                "last_name": "Smith",
                "inspire_roles": ["supervisor"],
            },
        ],
        "corporate_author": ["CERN", "NASA"],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = AuthorsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    # Check corporate authors
    corporate_authors = [
        c for c in result if c["person_or_org"]["type"] == "organizational"
    ]
    assert len(corporate_authors) == 2
    assert corporate_authors[0]["person_or_org"]["name"] == "CERN"
    assert corporate_authors[1]["person_or_org"]["name"] == "NASA"


def test_transform_contributors(running_app):
    """Test ContributorsMapper."""
    src_metadata = {
        "authors": [
            {
                "first_name": "John",
                "last_name": "Doe",
                "inspire_roles": ["author"],
            },
            {
                "first_name": "Jane",
                "last_name": "Smith",
                "inspire_roles": ["supervisor"],
            },
        ],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = ContributorsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    # Should include supervisors (author went to creators)
    assert len(result) == 1  # 1 supervisor


def test_transform_creatibutors(running_app):
    """Test CreatibutorsMapper._transform_creatibutors."""
    authors = [
        {
            "first_name": "John",
            "last_name": "Doe",
            "inspire_roles": ["author"],
            "affiliations": [{"value": "CERN"}],
            "ids": [{"schema": "ORCID", "value": "0000-0000-0000-0000"}],
        }
    ]

    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    mapper = CreatibutorsMapper()

    result = mapper._transform_creatibutors(authors, ctx)

    assert len(result) == 1
    author = result[0]
    assert author["person_or_org"]["given_name"] == "John"
    assert author["person_or_org"]["family_name"] == "Doe"
    assert author["person_or_org"]["name"] == "Doe, John"
    assert author["role"] == {"id": "author"}
    assert author["affiliations"] == [{"name": "CERN"}]
    assert author["person_or_org"]["identifiers"] == [
        {"identifier": "0000-0000-0000-0000", "scheme": "orcid"}
    ]


def test_transform_author_identifiers(running_app):
    """Test CreatibutorsMapper._transform_author_identifiers."""
    author = {
        "ids": [
            {"schema": "ORCID", "value": "0000-0000-0000-0000"},
            {"schema": "INSPIRE ID", "value": "INSPIRE-12345"},
            {"schema": "UNKNOWN", "value": "unknown"},
        ]
    }

    mapper = CreatibutorsMapper()
    result = mapper._transform_author_identifiers(author)

    assert len(result) == 2  # Only ORCID and INSPIRE ID should be included
    assert {"identifier": "0000-0000-0000-0000", "scheme": "orcid"} in result
    assert {"identifier": "INSPIRE-12345", "scheme": "inspire_author"} in result


def test_transform_author_affiliations(running_app):
    """Test CreatibutorsMapper._transform_author_affiliations without ROR identifiers."""
    author = {
        "affiliations": [
            {"value": "CERN"},
            {"value": "MIT"},
            {},  # Empty affiliation should be ignored
        ]
    }

    mapper = CreatibutorsMapper()
    result = mapper._transform_author_affiliations(author)

    assert len(result) == 2
    assert {"name": "CERN"} in result
    assert {"name": "MIT"} in result


def test_transform_author_affiliations_with_ror(running_app):
    """Test CreatibutorsMapper._transform_author_affiliations with ROR identifiers."""
    author = {
        "affiliations": [
            {"value": "IJCLab, Orsay"},
            {"value": "CERN"},
        ],
        "affiliations_identifiers": [
            {"value": "grid.460789.4", "schema": "GRID"},
            {"value": "grid.9132.9", "schema": "GRID"},
            {"value": "https://ror.org/03gc1p724", "schema": "ROR"},
            {"value": "https://ror.org/01ggx4157", "schema": "ROR"},
        ],
    }

    mapper = CreatibutorsMapper()
    result = mapper._transform_author_affiliations(author)

    assert len(result) == 2
    assert {"id": "03gc1p724"} in result
    assert {"id": "01ggx4157"} in result


def test_transform_author_affiliations_with_ror_partial(running_app):
    """Test fallback to name when ROR count is less than affiliations count."""
    author = {
        "affiliations": [
            {"value": "IJCLab, Orsay"},
            {"value": "CERN"},
            {"value": "Unknown Institute"},
        ],
        "affiliations_identifiers": [
            {"value": "https://ror.org/03gc1p724", "schema": "ROR"},
            {"value": "https://ror.org/01ggx4157", "schema": "ROR"},
        ],
    }

    mapper = CreatibutorsMapper()
    result = mapper._transform_author_affiliations(author)

    assert len(result) == 3
    assert {"id": "03gc1p724"} in result
    assert {"id": "01ggx4157"} in result
    assert {"name": "Unknown Institute"} in result


def test_transform_author_affiliations_with_mixed_identifiers(running_app):
    """Test non-ROR identifiers do not shift ROR affiliation matching."""
    author = {
        "affiliations": [
            {"value": "University of Paris"},
            {"value": "CERN"},
        ],
        "affiliations_identifiers": [
            {"value": "grid.example", "schema": "GRID"},
            {"value": "https://ror.org/01ggx4157", "schema": "ROR"},
        ],
    }

    mapper = CreatibutorsMapper()
    result = mapper._transform_author_affiliations(author)

    assert result == [{"name": "University of Paris"}, {"id": "01ggx4157"}]


def test_transform_copyrights_complete(running_app):
    """Test CopyrightMapper with holder, year, material, url (statement ignored)."""
    src_metadata = {
        "copyright": [
            {
                "holder": "CERN",
                "year": 2023,
                "statement": "All rights reserved",
                "url": "https://cern.ch",
                "material": "publication",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = CopyrightMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == "© CERN 2023 (publication), https://cern.ch"


def test_transform_copyrights_multiple(running_app):
    """Test CopyrightMapper with multiple copyrights; statement-only is ignored."""
    src_metadata = {
        "copyright": [
            {"holder": "CERN", "year": 2023},
            {"holder": "Springer", "year": 2024},
            {"statement": "CC BY 4.0"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = CopyrightMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == "© CERN 2023<br />© Springer 2024"


def test_transform_copyrights_empty(running_app):
    """Test CopyrightMapper with empty copyright."""
    src_metadata = {"copyright": [{}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = CopyrightMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result is None


def test_transform_copyrights_holder_only(running_app):
    """Test CopyrightMapper with holder only."""
    src_metadata = {"copyright": [{"holder": "CERN"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = CopyrightMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == "© CERN"


def test_transform_copyrights_year_only(running_app):
    """Test CopyrightMapper with year only."""
    src_metadata = {"copyright": [{"year": 2023}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = CopyrightMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == "© 2023"


def test_transform_abstracts(running_app):
    """Test DescriptionMapper."""
    src_metadata = {
        "abstracts": [
            {"value": "This is the main abstract"},
            {"value": "This is another abstract"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DescriptionMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == "This is the main abstract"


def test_transform_abstracts_empty(running_app):
    """Test DescriptionMapper with no abstracts."""
    src_metadata = {"abstracts": []}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = DescriptionMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result is None


def test_transform_subjects(running_app):
    """Test SubjectsMapper."""
    src_metadata = {
        "keywords": [
            {"value": "quantum mechanics"},
            {"value": "physics"},
            {},  # Empty keyword should be ignored
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = SubjectsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert len(result) == 2
    assert {"subject": "quantum mechanics"} in result
    assert {"subject": "physics"} in result


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.pycountry")
def test_transform_languages(mock_pycountry, running_app):
    """Test LanguagesMapper."""
    mock_lang = Mock()
    mock_lang.alpha_3 = "eng"
    mock_pycountry.languages.get.return_value = mock_lang

    src_metadata = {"languages": ["en"]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = LanguagesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == [{"id": "eng"}]


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.pycountry")
def test_transform_languages_invalid(mock_pycountry, running_app):
    """Test LanguagesMapper with invalid language."""
    mock_pycountry.languages.get.return_value = None

    src_metadata = {"languages": ["invalid"]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = LanguagesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == []
    assert len(ctx.errors) == 1


def test_transform_subjects_dedupes_case_insensitive(running_app):
    """Duplicate keywords (any case) collapse to the first spelling."""
    src_metadata = {
        "keywords": [
            {"value": "CMS"},
            {"value": "cms"},
            {"value": " CMS "},
            {"value": "physics"},
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = SubjectsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == [{"subject": "CMS"}, {"subject": "physics"}]


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.pycountry")
def test_transform_languages(mock_pycountry, running_app):
    """Test LanguagesMapper."""
    mock_lang = Mock()
    mock_lang.alpha_3 = "eng"
    mock_pycountry.languages.get.return_value = mock_lang

    src_metadata = {"languages": ["en"]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = LanguagesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == [{"id": "eng"}]


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.pycountry")
def test_transform_languages_invalid(mock_pycountry, running_app):
    """Test LanguagesMapper with invalid language."""
    mock_pycountry.languages.get.return_value = None

    src_metadata = {"languages": ["invalid"]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = LanguagesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == []
    assert len(ctx.errors) == 1


def test_transform_additional_descriptions(running_app):
    """Test AdditionalDescriptionsMapper."""
    src_metadata = {
        "abstracts": [
            {"value": "Main abstract"},
            {"value": "Additional abstract"},
        ],
        "book_series": [{"title": "Series Title", "volume": "Vol. 1"}],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = AdditionalDescriptionsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert len(result) == 3
    assert {
        "description": "Additional abstract",
        "type": {"id": "abstract"},
    } in result
    assert {
        "description": "Series Title",
        "type": {"id": "series-information"},
    } in result
    assert {"description": "Vol. 1", "type": {"id": "series-information"}} in result


def test_transform_additional_descriptions_public_notes(running_app):
    """Test public_notes map to additional_descriptions as technical-info."""
    src_metadata = {
        "public_notes": [
            {
                "value": "7 pages, 2 figures, proceedings for ACAT24",
                "source": "arXiv",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = AdditionalDescriptionsMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == [
        {
            "description": "7 pages, 2 figures, proceedings for ACAT24",
            "type": {"id": "technical-info"},
        }
    ]


def test_transform_files(running_app):
    """Test FilesMapper."""
    src_metadata = {
        "documents": [
            {
                "filename": "test",
                "key": "abc123",
                "url": "https://example.com/file",
                "description": "Test file",
                "original_url": "https://original.com/file",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FilesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result["enabled"] is True
    assert "test.pdf" in result["entries"]

    file_entry = result["entries"]["test.pdf"]
    assert file_entry["checksum"] == "md5:abc123"
    assert file_entry["key"] == "test.pdf"
    assert file_entry["source_url"] == "https://example.com/file"
    assert file_entry["metadata"]["description"] == "Test file"
    assert file_entry["metadata"]["original_url"] == "https://original.com/file"


def test_transform_no_files_error(running_app):
    """Test FilesMapper with no files."""
    src_metadata = {
        "control_number": 12345,
        "documents": [],  # No documents/files
        "document_type": ["thesis"],
        "titles": [{"title": "Test Title"}],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.THESIS, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FilesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == {"enabled": False}


def test_transform_imprint_place(running_app):
    """Test ImprintMapper."""
    src_metadata = {
        "imprints": [{"place": "Geneva", "publisher": "CERN"}],
        "control_number": 12345,
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = ImprintMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert "place" in result
    assert result["place"] == "Geneva"


def test_transform_imprint_place_no_imprints(running_app):
    """Test ImprintMapper when no imprints are present."""
    src_metadata = {
        "imprints": [],
        "control_number": 12345,
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = ImprintMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    assert result == {}


def test_transform_files_figures_omitted(running_app):
    """Test that figure type files are omitted from file transformation."""
    src_metadata = {
        "control_number": 12345,
        "documents": [
            {
                "filename": "thesis.pdf",
                "key": "doc123",
                "url": "https://example.com/thesis.pdf",
            }
        ],
        "figures": [
            {
                "filename": "figure1.pdf",
                "key": "fig123",
                "url": "https://example.com/figure1.pdf",
            },
            {
                "filename": "figure2.png",
                "key": "fig456",
                "url": "https://example.com/figure2.png",
            },
        ],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.THESIS, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FilesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    # Documents should be included
    assert "thesis.pdf" in result["entries"]

    # Figures should be omitted/ignored (FilesMapper only processes documents)
    assert "figure1.pdf" not in result["entries"]
    assert "figure2.png" not in result["entries"]

    # Only one file (the document) should be present
    assert len(result["entries"]) == 1


def test_transform_files_pdf_extension(running_app):
    """Test FilesMapper adds .pdf extension when missing."""
    src_metadata = {
        "documents": [
            {
                "filename": "document.pdf",
                "key": "abc123",
                "url": "https://example.com/file",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = FilesMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    result = mapper.map_value(src_record, ctx, logger)

    # Should not add .pdf extension if already present
    assert "document.pdf" in result["entries"]


def test_transform_files_pdf_substring_is_not_an_extension(running_app):
    """Test filenames containing 'pdf' still receive a .pdf extension."""
    src_metadata = {
        "documents": [
            {
                "filename": "Fulltext_pdf_paper",
                "key": "abc123",
                "url": "https://example.com/file",
            }
        ]
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    mapper = FilesMapper()

    result = mapper.map_value(
        {"metadata": src_metadata, "created": "2023-01-01"},
        ctx,
        Logger(inspire_id="12345"),
    )

    assert "Fulltext_pdf_paper.pdf" in result["entries"]


def test_transform_publisher(running_app):
    """Test PublisherMapper."""
    src_metadata = {"imprints": [{"publisher": "Test Publisher"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = PublisherMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    publisher = mapper.map_value(src_record, ctx, logger)

    assert publisher == "Test Publisher"


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.parse_edtf")
def test_transform_publication_date_from_imprint(mock_parse_edtf, running_app):
    """Test PublicationDateMapper from imprint."""
    mock_parse_edtf.return_value = "2023"

    src_metadata = {"imprints": [{"date": "2023"}]}
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = PublicationDateMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    date = mapper.map_value(src_record, ctx, logger)

    assert date == "2023"


@patch("cds_rdm.inspire_harvester.transform.mappers.basic_metadata.parse_edtf")
def test_transform_publication_date_parse_exception(mock_parse_edtf, running_app):
    """Test PublicationDateMapper with parse exception."""
    mock_parse_edtf.side_effect = ParseException("Invalid date")

    src_metadata = {
        "control_number": 12345,
        "imprints": [{"date": "invalid"}],
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.OTHER, inspire_id="12345"
    )
    logger = Logger(inspire_id="12345")
    mapper = PublicationDateMapper()
    src_record = {"metadata": src_metadata, "created": "2023-01-01"}

    date = mapper.map_value(src_record, ctx, logger)

    assert date is None
    assert len(ctx.errors) == 1


def test_transform_conference_mapper(running_app):
    """Test ConferenceMapper builds meeting entries from the conference record."""
    from unittest.mock import MagicMock, patch

    from cds_rdm.inspire_harvester.transform.mappers.custom_fields import (
        ConferenceMapper,
    )

    src_record = {
        "metadata": {
            "publication_info": [
                {
                    "cnum": "C19-05-19.1",
                    "conf_acronym": "IPAC2019",
                    "conference_record": {
                        "$ref": "https://inspirehep.net/api/conferences/1732175"
                    },
                },
                {"cnum": "C19-05-19.1"},
                {"journal_title": "Some Journal"},
            ]
        }
    }
    response = MagicMock()
    response.json.return_value = {
        "metadata": {
            "titles": [{"title": "10th International Particle Accelerator Conference"}],
            "acronyms": ["IPAC 2019"],
            "opening_date": "2019-05-19",
            "closing_date": "2019-05-24",
            "addresses": [{"cities": ["Melbourne"], "country": "Australia"}],
        }
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.CONFERENCE_PAPER, inspire_id="1745667"
    )
    with patch(
        "cds_rdm.inspire_harvester.transform.mappers.custom_fields.requests.get",
        return_value=response,
    ):
        result = ConferenceMapper().map_value(
            src_record, ctx, Logger(inspire_id="1745667")
        )

    assert result == [
        {
            "title": "10th International Particle Accelerator Conference",
            "acronym": "IPAC 2019",
            "dates": "19-24 May 2019",
            "place": "Melbourne, Australia",
            "identifiers": [{"identifier": "C19-05-19.1", "scheme": "inspire"}],
        }
    ]


def test_transform_conference_mapper_fetch_fails(running_app):
    """Test ConferenceMapper falls back to INSPIRE data when the fetch fails."""
    from unittest.mock import patch

    import requests

    from cds_rdm.inspire_harvester.transform.mappers.custom_fields import (
        ConferenceMapper,
    )

    src_record = {
        "metadata": {
            "publication_info": [
                {
                    "cnum": "C23-09-25.2",
                    "conference_record": {
                        "$ref": "https://inspirehep.net/api/conferences/2647160"
                    },
                }
            ]
        }
    }
    ctx = MetadataSerializationContext(
        resource_type=ResourceType.CONFERENCE_PAPER, inspire_id="2734694"
    )
    with patch(
        "cds_rdm.inspire_harvester.transform.mappers.custom_fields.requests.get",
        side_effect=requests.ConnectionError("boom"),
    ):
        result = ConferenceMapper().map_value(
            src_record, ctx, Logger(inspire_id="2734694")
        )

    assert result == [
        {
            "title": "C23-09-25.2",
            "identifiers": [{"identifier": "C23-09-25.2", "scheme": "inspire"}],
        }
    ]
    assert ctx.errors == []


def _ctx():
    return MetadataSerializationContext(
        resource_type=ResourceType.ARTICLE, inspire_id="12345"
    )


@pytest.mark.parametrize("material", ["erratum", "corrigendum", "addendum", "Erratum"])
@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_correction_is_not_main(mock_is_doi, material, running_app):
    """Erratum/corrigendum/addendum DOIs never become the main DOI."""
    mock_is_doi.return_value = True
    src_record = {
        "metadata": {
            "dois": [
                {"value": "10.1000/correction", "material": material},
                {"value": "10.1000/main", "material": "publication"},
            ]
        }
    }
    ctx = _ctx()

    result = DOIMapper().map_value(src_record, ctx, Logger(inspire_id="12345"))

    assert result["doi"]["identifier"] == "10.1000/main"
    assert ctx.correction_dois == [("10.1000/correction", material.lower())]
    assert ctx.extra_related_dois == []
    assert not ctx.errors


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_dois_correction_invalid(mock_is_doi, running_app):
    """An invalid correction DOI is reported and skipped."""
    mock_is_doi.side_effect = lambda v: v != "bad"
    src_record = {
        "metadata": {
            "dois": [
                {"value": "10.1000/main"},
                {"value": "bad", "material": "erratum"},
            ]
        }
    }
    ctx = _ctx()

    DOIMapper().map_value(src_record, ctx, Logger(inspire_id="12345"))

    assert ctx.correction_dois == []
    assert any("DOI validation failed" in e for e in ctx.errors)


@patch("cds_rdm.inspire_harvester.transform.mappers.identifiers.is_doi")
def test_transform_related_identifiers_correction_dois(mock_is_doi, running_app):
    """Correction DOIs become issupplementedby related identifiers."""
    mock_is_doi.return_value = True
    ctx = _ctx()
    ctx.correction_dois.append(("10.1000/err", "erratum"))
    ctx.correction_dois.append(("10.1000/add", "addendum"))
    src_record = {"metadata": {"dois": [{"value": "10.1000/main"}]}}

    result = RelatedIdentifiersMapper().map_value(
        src_record, ctx, Logger(inspire_id="12345")
    )

    for doi in ("10.1000/err", "10.1000/add"):
        assert {
            "identifier": doi,
            "scheme": "doi",
            "relation_type": {"id": "issupplementedby"},
            "resource_type": {"id": "publication-other"},
        } in result


def _documents(*filenames, **extra):
    return {
        "metadata": {
            "documents": [
                {
                    "filename": name,
                    "key": f"key{i}",
                    "url": f"https://example.com/{i}",
                    **extra,
                }
                for i, name in enumerate(filenames)
            ]
        }
    }


def test_transform_files_tags_correction_files(running_app):
    """Correction files are tagged in their description; the filename is unchanged."""
    src_record = _documents("Erratum.pdf", "document.pdf")

    result = FilesMapper().map_value(src_record, _ctx(), Logger(inspire_id="12345"))

    assert "default_preview" not in result
    assert result["entries"]["Erratum.pdf"]["metadata"]["description"] == "erratum"
    assert "description" not in result["entries"]["document.pdf"]["metadata"]


def test_transform_files_tags_correction_from_material(running_app):
    """The correction is detected from material as well as from the filename."""
    src_record = _documents("a.pdf", "b.pdf")
    src_record["metadata"]["documents"][0]["material"] = "Corrigendum"

    result = FilesMapper().map_value(src_record, _ctx(), Logger(inspire_id="12345"))

    assert result["entries"]["a.pdf"]["metadata"]["description"] == "corrigendum"
    assert "description" not in result["entries"]["b.pdf"]["metadata"]


def test_article_files_mapper_keeps_correction_files(running_app):
    """Article files without source/material are dropped, corrections are kept."""
    src_record = _documents("document.pdf", "erratum.pdf")

    result = ArticleFilesMapper().map_value(
        src_record, _ctx(), Logger(inspire_id="12345")
    )

    assert list(result["entries"]) == ["erratum.pdf"]
