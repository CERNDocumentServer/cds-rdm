# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""INSPIRE to CDS harvester config module."""
from cds_rdm.inspire_harvester.transform.mappers.article import (
    ArticleDescriptionMapper,
    ArticleDOIMapper,
    ArticleFilesMapper,
    ArticleTitleMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.basic_metadata import (
    AdditionalDescriptionsMapper,
    AdditionalTitlesMapper,
    CopyrightMapper,
    DescriptionMapper,
    LanguagesMapper,
    LicensesMapper,
    PublicationDateMapper,
    PublisherMapper,
    ResourceTypeMapper,
    SubjectsMapper,
    TitleMapper,
    WithdrawnMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.contributors import (
    AuthorsMapper,
    ContributorsMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.custom_fields import (
    CERNFieldsMapper,
    ConferenceMapper,
    ImprintMapper,
    JournalMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.files import FilesMapper
from cds_rdm.inspire_harvester.transform.mappers.funding import FundingMapper
from cds_rdm.inspire_harvester.transform.mappers.identifiers import (
    DOIMapper,
    IdentifiersMapper,
    RelatedIdentifiersMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.preprint import (
    PreprintDescriptionMapper,
    PreprintDOIMapper,
    PreprintFilesMapper,
    PreprintTitleMapper,
)
from cds_rdm.inspire_harvester.transform.mappers.thesis import (
    ThesisContributorsMapper,
    ThesisDefenceDateMapper,
    ThesisProgrammesMapper,
    ThesisPublicationDateMapper,
    ThesisTypeMappers,
    ThesisUniversityMappers,
)
from cds_rdm.inspire_harvester.transform.policies import MapperPolicy
from cds_rdm.inspire_harvester.transform.resource_types import ResourceType

BASE_MAPPERS = (
    FilesMapper(),
    ResourceTypeMapper(),
    DOIMapper(),
    TitleMapper(),
    AdditionalTitlesMapper(),
    AuthorsMapper(),
    ContributorsMapper(),
    PublisherMapper(),
    PublicationDateMapper(),
    CopyrightMapper(),
    LicensesMapper(),
    DescriptionMapper(),
    AdditionalDescriptionsMapper(),
    SubjectsMapper(),
    LanguagesMapper(),
    FundingMapper(),
    ImprintMapper(),
    JournalMapper(),
    CERNFieldsMapper(),
    ConferenceMapper(),
    IdentifiersMapper(),
    RelatedIdentifiersMapper(),
    WithdrawnMapper(),
)

THESIS_MAPPERS = (
    ThesisDefenceDateMapper(),
    ThesisUniversityMappers(),
    ThesisTypeMappers(),
    ThesisProgrammesMapper(),
)

inspire_mapper_policy = MapperPolicy(base=BASE_MAPPERS)

mapper_policy = MapperPolicy(
    base=BASE_MAPPERS,
    add={
        ResourceType.THESIS: THESIS_MAPPERS,
    },
    # if you had a generic mapper in base, you'd replace it here
    replace={
        (
            ResourceType.THESIS,
            "metadata.publication_date",
        ): ThesisPublicationDateMapper(),
        (ResourceType.THESIS, "metadata.contributors"): ThesisContributorsMapper(),
        (ResourceType.ARTICLE, "files"): ArticleFilesMapper(),
        (ResourceType.ARTICLE, "pids"): ArticleDOIMapper(),
        (ResourceType.ARTICLE, "metadata.title"): ArticleTitleMapper(),
        (ResourceType.ARTICLE, "metadata.description"): ArticleDescriptionMapper(),
        (ResourceType.PREPRINT, "files"): PreprintFilesMapper(),
        (ResourceType.PREPRINT, "pids"): PreprintDOIMapper(),
        (ResourceType.PREPRINT, "metadata.title"): PreprintTitleMapper(),
        (ResourceType.PREPRINT, "metadata.description"): PreprintDescriptionMapper(),
    },
)
