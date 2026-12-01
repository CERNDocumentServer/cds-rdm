# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""ISNPIRE harvester job tests."""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from invenio_access.permissions import system_identity
from invenio_rdm_records.proxies import current_rdm_records_service
from invenio_rdm_records.records.api import RDMRecord

from .utils import mock_requests_get, run_harvester_mock

DATA_DIR = Path(__file__).parent / "data"

expected_result_1 = {
    "metadata": {
        "resource_type": {
            "id": "publication-dissertation",
            "title": {"en": "Thesis", "de": "Abschlussarbeit"},
        },
        "creators": [
            {
                "person_or_org": {
                    "type": "personal",
                    "name": "Portman, Natalie",
                    "given_name": "Natalie",
                    "family_name": "Portman",
                },
                "affiliations": [{"name": "Budapest, Tech. U"}],
            }
        ],
        "contributors": [
            {
                "affiliations": [
                    {
                        "name": "Budapest, Tech. U",
                    },
                ],
                "person_or_org": {
                    "family_name": "DiCaprio",
                    "given_name": "Leonardo",
                    "name": "DiCaprio, Leonardo",
                    "type": "personal",
                },
                "role": {
                    "id": "supervisor",
                    "title": {
                        "en": "Supervisor",
                    },
                },
            },
            {
                "affiliations": [
                    {
                        "name": "Wigner RCP, Budapest",
                    },
                ],
                "person_or_org": {
                    "family_name": "Bullock",
                    "given_name": "Sandra",
                    "name": "Bullock, Sandra",
                    "type": "personal",
                },
                "role": {
                    "id": "supervisor",
                    "title": {
                        "en": "Supervisor",
                    },
                },
            },
        ],
        "title": "Fragmentation through Heavy and Light-flavor Measurements with the LHC ALICE Experiment",
        "publication_date": "2024",
        "languages": [{"id": "eng", "title": {"en": "English", "da": "Engelsk"}}],
        "related_identifiers": [
            {
                "identifier": "https://wigner.hu/~vertesi/publ/24-PhD-Thesis-VargaZ.pdf",
                "relation_type": {
                    "id": "references",
                    "title": {
                        "en": "References",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "url",
            },
            {
                "identifier": "2840463",
                "relation_type": {
                    "id": "isvariantformof",
                    "title": {
                        "en": "is variant of",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "inspire",
            },
        ],
        "description": "A few microseconds after the Big Bang, the universe was filled with an extremely hot and dense mixture of particles moving at near light speed.",
    },
    "custom_fields": {
        "cern:accelerators": [
            {
                "id": "CERN LHC",
                "title": {
                    "en": "CERN LHC",
                },
            },
        ],
        "cern:experiments": [
            {
                "id": "ALICE",
                "title": {
                    "en": "ALICE",
                },
            },
        ],
        "cern:programmes": {
            "id": "None",
            "title": {
                "en": "No program participation",
            },
        },
        "thesis:thesis": {
            "type": "PhD",
            "university": "Budapest, Tech. University",
        },
    },
}

expected_result_2 = {
    "metadata": {
        "resource_type": {
            "id": "publication-dissertation",
            "title": {"en": "Thesis", "de": "Abschlussarbeit"},
        },
        "creators": [
            {
                "person_or_org": {
                    "type": "personal",
                    "name": "Chalamet, Timothee",
                    "given_name": "Timothee",
                    "family_name": "Chalamet",
                },
                "affiliations": [{"name": "U. Grenoble Alpes"}],
            }
        ],
        "contributors": [
            {
                "person_or_org": {
                    "family_name": "Parker",
                    "given_name": "Sylvia",
                    "name": "Parker, Sylvia",
                    "type": "personal",
                },
                "role": {
                    "id": "supervisor",
                    "title": {
                        "en": "Supervisor",
                    },
                },
            },
        ],
        "title": "Performance of the Electromagnetic Calorimeter of AMS-02 on the International Space Station ans measurement of the positronic fraction in the 1.5 – 350 GeV energy range",
        "publication_date": "2014",
        "subjects": [
            {"subject": "Multivariate analysis"},
            {"subject": "Proton rejection"},
            {"subject": "Positronic fraction"},
            {"subject": "Astroparticles"},
            {"subject": "Alpha Magnetic Spectrometer"},
            {"subject": "thesis"},
            {"subject": "calorimeter: electromagnetic"},
            {"subject": "performance"},
            {"subject": "AMS"},
            {"subject": "charged particle: irradiation"},
            {"subject": "attenuation"},
            {"subject": "data analysis method"},
        ],
        "related_identifiers": [
            {
                "identifier": "tel-01155127",
                "relation_type": {
                    "id": "isvariantformof",
                    "title": {
                        "en": "is variant of",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "cdsrn",
            },
            {
                "identifier": "2014GRENY012",
                "relation_type": {
                    "id": "isvariantformof",
                    "title": {
                        "en": "is variant of",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "cdsrn",
            },
            {
                "identifier": "https://tel.archives-ouvertes.fr/tel-01155127/",
                "relation_type": {
                    "id": "references",
                    "title": {
                        "en": "References",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "url",
            },
            {
                "identifier": "https://tel.archives-ouvertes.fr/tel-01155127",
                "relation_type": {
                    "id": "references",
                    "title": {
                        "en": "References",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "url",
            },
            {
                "identifier": "1452604",
                "relation_type": {
                    "id": "isvariantformof",
                    "title": {
                        "en": "is variant of",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "inspire",
            },
        ],
        "description": "The AMS-02 experiment is a particle detector installed on the International Space Station (ISS) since May 2011, which measures the characteristics of the cosmic rays to bring answers to the problematics risen by the astroparticle physics since a few decades, in particular the study of dark matter and the search of antimatter. The phenomenological aspects of the physics of cosmic rays are reviewed in a first part.",
    },
    "custom_fields": {
        "cern:programmes": {
            "id": "None",
            "title": {
                "en": "No program participation",
            },
        },
        "thesis:thesis": {
            "type": "PhD",
            "university": "University Grenoble Alpes",
        },
    },
}

expected_result_3 = {
    "metadata": {
        "resource_type": {
            "id": "publication-dissertation",
            "title": {"en": "Thesis", "de": "Abschlussarbeit"},
        },
        "creators": [
            {
                "person_or_org": {
                    "type": "personal",
                    "name": "Maradona Franco, Diego Armando",
                    "given_name": "Diego Armando",
                    "family_name": "Maradona Franco",
                },
                "affiliations": [{"name": "San Luis Potosi U"}],
            }
        ],
        "contributors": [
            {
                "affiliations": [
                    {
                        "name": "San Luis Potosi U",
                    },
                ],
                "person_or_org": {
                    "family_name": "Termopolis",
                    "given_name": "Mia",
                    "name": "Termopolis, Mia",
                    "type": "personal",
                },
                "role": {
                    "id": "supervisor",
                    "title": {
                        "en": "Supervisor",
                    },
                },
            },
        ],
        "title": "Medición del tiempo de vida del K+ en el experimento NA62",
        "publication_date": "2024-05",
        "languages": [{"id": "spa", "title": {"en": "Spanish"}}],
        "related_identifiers": [
            {
                "identifier": (
                    "https://www.ifisica.uaslp.mx/~jurgen/"
                    "AkbarEmmanuelDiazRodarte-Lic.pdf"
                ),
                "relation_type": {
                    "id": "references",
                    "title": {
                        "en": "References",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "url",
            },
            {
                "identifier": "https://www.ifisica.uaslp.mx/~jurgen/Theses.html",
                "relation_type": {
                    "id": "references",
                    "title": {
                        "en": "References",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "url",
            },
            {
                "identifier": "2802969",
                "relation_type": {
                    "id": "isvariantformof",
                    "title": {
                        "en": "is variant of",
                    },
                },
                "resource_type": {
                    "id": "publication-dissertation",
                    "title": {
                        "de": "Abschlussarbeit",
                        "en": "Thesis",
                    },
                },
                "scheme": "inspire",
            },
        ],
        "description": "In the present study the possibility of measuring the lifetime of the positively charged Kaon , K+, is investigated , by using data and framework produced by the experiment NA62 of the European Organization for Nuclear Research (CERN).",
    },
    "custom_fields": {
        'cern:experiments': [
            {
                'id': 'NA62',
                'title': {
                    'en': 'NA62',
                },
            },
        ],
        "cern:programmes": {
            "id": "None",
            "title": {
                "en": "No program participation",
            },
        },
        "thesis:thesis": {
            "type": "Bachelor",
            "university": "San Luis Potosi University",
        },
    },
}


def tranformation(record_pid, expected_result):
    record = current_rdm_records_service.read(system_identity, record_pid)
    record_dict = record.to_dict()
    assert expected_result["metadata"] == record_dict["metadata"]
    assert expected_result["custom_fields"] == record_dict["custom_fields"]


def test_inspire_job(running_app, scientific_community):
    """Test the whole flow of an INSPIRE job."""
    ds_config = {
        "config": {
            "readers": [
                {
                    "type": "inspire-http-reader",
                    "args": {
                        "since": "2024-11-15",
                        "until": "2025-01-09",
                    },
                },
            ],
            "transformers": [{"type": "inspire-json-transformer"}],
            "writers": [
                {
                    "type": "async",
                    "args": {
                        "writer": {
                            "type": "inspire-writer",
                        }
                    },
                }
            ],
            "batch_size": 100,
            "write_many": True,
        }
    }

    def mock_requests_get_pagination(
        url,
        headers={"Accept": "application/vnd+inspire.record.expanded+json"},
        stream=True,
    ):
        page_1_file = DATA_DIR / "inspire_response_15_records_page_1.json"
        page_2_file = DATA_DIR / "inspire_response_15_records_page_2.json"

        url_page_1 = "https://inspirehep.net/api/literature?q=%28_collections%3A%22CDS+Hidden%22+OR+_collections%3ALiterature%29+AND+_oai.sets%3AForCDS+AND+du+%3E%3D+2024-11-15+AND+du+%3C%3D+2025-01-09"
        url_page_2 = "https://inspirehep.net/api/literature/?q=%28_collections%3A%22CDS+Hidden%22+OR+_collections%3ALiterature%29+AND+_oai.sets%3AForCDS+AND+du+%3E%3D+2024-11-15+AND+du+%3C%3D+2025-01-09&size=10&page=2"

        filepath = ""
        # Parse the URL
        parsed = urlparse(url)

        # Parse query parameters
        params = parse_qs(parsed.query)
        page = params.get("page", [None])[0]

        if not page or page == "1":
            filepath = page_1_file
        elif page and page == "2":
            filepath = page_2_file

        content = ""
        if filepath:
            with open(
                filepath,
                "r",
            ) as f:
                content = json.load(f)
        return mock_requests_get(url, mock_content=content)

    run_harvester_mock(ds_config, mock_requests_get_pagination)

    RDMRecord.index.refresh()
    created_records = current_rdm_records_service.search(system_identity)

    # All 15 records create successfully (multi-DOI records keep one as main PID)
    assert created_records.total == 15

    created_record1 = current_rdm_records_service.search(
        system_identity,
        params={"q": f"metadata.related_identifiers.identifier:2840463"},
    )

    created_record2 = current_rdm_records_service.search(
        system_identity,
        params={"q": f"metadata.related_identifiers.identifier:1452604"},
    )

    created_record3 = current_rdm_records_service.search(
        system_identity,
        params={"q": f"metadata.related_identifiers.identifier:2802969"},
    )

    tranformation(created_record1.to_dict()["hits"]["hits"][0]["id"], expected_result_1)

    tranformation(created_record2.to_dict()["hits"]["hits"][0]["id"], expected_result_2)

    tranformation(created_record3.to_dict()["hits"]["hits"][0]["id"], expected_result_3)


def test_inspire_job_recovers_pagination_shift(running_app, scientific_community, caplog):
    """Full harvest persists a record skipped by mid-pagination INSPIRE shifts."""
    page_1_file = DATA_DIR / "inspire_response_15_records_page_1.json"
    page_2_file = DATA_DIR / "inspire_response_15_records_page_2.json"
    with open(page_1_file) as f:
        page_1_data = json.load(f)
    with open(page_2_file) as f:
        page_2_data = json.load(f)

    by_id = {
        str(hit["id"]): hit
        for hit in page_1_data["hits"]["hits"] + page_2_data["hits"]["hits"]
    }
    # Known-good thesis fixtures from test_inspire_job.
    record_a = by_id["2802969"]
    record_b = by_id["1452604"]
    record_c = by_id["2840463"]  # skipped in first pass
    skipped_id = str(record_c["id"])

    page_1 = {
        "hits": {"total": 3, "hits": [record_a, record_b]},
        "links": {
            "next": (
                "https://inspirehep.net/api/literature"
                "?q=_oai.sets%3AForCDS+AND+du+%3E%3D+2024-11-15+AND+du+%3C%3D+2025-01-09"
                "&size=2&page=2"
            )
        },
    }
    # After a live update, record C moved off page 2, so the first pass never
    # sees it and harvests 2 of the reported 3 records.
    page_2_shifted = {
        "hits": {"total": 3, "hits": []},
        "links": {},
    }
    # By the time the reader harvests again, record C is back in view.
    page_2_retry = {
        "hits": {"total": 3, "hits": [record_c]},
        "links": {},
    }
    page_2_calls = {"n": 0}

    ds_config = {
        "config": {
            "readers": [
                {
                    "type": "inspire-http-reader",
                    "args": {
                        "since": "2024-11-15",
                        "until": "2025-01-09",
                    },
                },
            ],
            "transformers": [{"type": "inspire-json-transformer"}],
            "writers": [
                {
                    "type": "async",
                    "args": {
                        "writer": {
                            "type": "inspire-writer",
                        }
                    },
                }
            ],
            "batch_size": 100,
            "write_many": True,
        }
    }

    def mock_requests_get_shift(
        url,
        headers={"Accept": "application/vnd+inspire.record.expanded+json"},
        stream=True,
    ):
        if "page=2" in url:
            page_2_calls["n"] += 1
            content = page_2_shifted if page_2_calls["n"] == 1 else page_2_retry
        else:
            content = page_1
        return mock_requests_get(url, mock_content=content)

    run_harvester_mock(ds_config, mock_requests_get_shift)

    RDMRecord.index.refresh()

    assert (
        "Harvested fewer INSPIRE records than reported; harvesting again."
        in caplog.text
    )
    assert "harvested=2, reported=3" in caplog.text
    assert skipped_id in caplog.text

    for inspire_id in (str(record_a["id"]), str(record_b["id"]), skipped_id):
        created = current_rdm_records_service.search(
            system_identity,
            params={"q": f"metadata.related_identifiers.identifier:{inspire_id}"},
        )
        assert created.total == 1, f"Expected CDS record for INSPIRE#{inspire_id}"

    # Explicitly prove the shifted record was persisted.
    skipped_record = current_rdm_records_service.search(
        system_identity,
        params={"q": f"metadata.related_identifiers.identifier:{skipped_id}"},
    )
    assert (
        skipped_record.to_dict()["hits"]["hits"][0]["metadata"]["title"]
        == record_c["metadata"]["titles"][0]["title"]
    )
