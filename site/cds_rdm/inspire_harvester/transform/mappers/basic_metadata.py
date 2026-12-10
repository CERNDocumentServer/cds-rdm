# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""INSPIRE to CDS harvester module."""

from dataclasses import dataclass

import pycountry
from babel_edtf import parse_edtf
from edtf.parser.grammar import ParseException
from flask import current_app

from cds_rdm.inspire_harvester.transform.mappers.mapper import MapperBase


@dataclass(frozen=True)
class ResourceTypeMapper(MapperBase):
    """Resource type mapper."""

    id = "metadata.resource_type.id"

    def map_value(self, src_record, ctx, logger):
        """Map resource type value."""
        return ctx.resource_type.value


@dataclass(frozen=True)
class TitleMapper(MapperBase):
    """Title mapper."""

    id = "metadata.title"

    def map_value(self, src_record, ctx, logger):
        """Map title value."""
        src_metadata = src_record.get("metadata", {})
        inspire_titles = src_metadata.get("titles", [])
        for title in inspire_titles:
            source = title.get("source", "").lower()
            if source and source in ["arxiv", "cds"]:
                return title["title"]
        return inspire_titles[0].get("title")


@dataclass(frozen=True)
class AdditionalTitlesMapper(MapperBase):
    """Additional titles mapper."""

    id = "metadata.additional_titles"

    def map_value(self, src_record, ctx, logger):
        """Map additional titles."""
        src_metadata = src_record.get("metadata", {})
        inspire_titles = src_metadata.get("titles", [])
        rdm_additional_titles = []
        seen_titles = []
        seen_subtitles = []
        if len(inspire_titles) > 1:
            seen_titles.append(inspire_titles[0])
        for i, inspire_title in enumerate(inspire_titles[1:]):
            try:

                _title = inspire_title.get("title")
                if _title and _title not in seen_titles:
                    seen_titles.append(_title)
                    alt_title = {
                        "title": _title,
                        "type": {
                            "id": "alternative-title",
                        },
                    }

                    rdm_additional_titles.append(alt_title)

                _subtitle = inspire_title.get("subtitle")
                if _subtitle and _subtitle not in seen_subtitles:
                    seen_subtitles.append(_subtitle)
                    subtitle = {
                        "title": _subtitle,
                        "type": {
                            "id": "subtitle",
                        },
                    }
                    rdm_additional_titles.append(subtitle)

            except Exception as e:
                ctx.errors.append(
                    f"Title transform failed. | details: index={i}, error={e}"
                )
        return rdm_additional_titles


@dataclass(frozen=True)
class PublisherMapper(MapperBase):
    """Publisher mapper."""

    id = "metadata.publisher"

    def validate(self, src, ctx):
        """Validate publisher data."""
        imprints = src.get("imprints", [])

        if len(imprints) > 1:
            ctx.errors.append(
                f"More than 1 imprint found. | details: count={len(imprints)}"
            )

    def map_value(self, src_record, ctx, logger):
        """Map publisher value."""
        src_metadata = src_record.get("metadata", {})
        imprints = src_metadata.get("imprints", [])
        imprint = None
        publisher = None
        if imprints:
            imprint = imprints[0]
            publisher = imprint.get("publisher")

        DATACITE_PREFIX = current_app.config["DATACITE_PREFIX"]
        dois = src_metadata.get("dois", [])

        has_cds_doi = next(
            (d["value"] for d in dois if d["value"].startswith(DATACITE_PREFIX)),
            False,
        )
        if has_cds_doi and not publisher:
            return "CERN"
        return publisher


@dataclass(frozen=True)
class PublicationDateMapper(MapperBase):
    """Publication date mapper."""

    id = "metadata.publication_date"

    def map_value(self, src_record, ctx, logger):
        """Transform publication date."""
        src_metadata = src_record.get("metadata", {})
        imprints = src_metadata.get("imprints", [])
        imprint_date = imprints[0].get("date") if imprints else None

        publication_info = src_metadata.get("publication_info", [])
        publication_date = publication_info[0].get("year") if publication_info else None

        creation_date = src_record.get("created")

        date = publication_date or imprint_date or creation_date
        if date and isinstance(date, int):
            date = str(date)
        try:
            parsed_date = str(parse_edtf(date))
            return parsed_date
        except ParseException as e:
            ctx.errors.append(
                f"Publication date transformation failed. | details: date={date}, error={e}"
            )


@dataclass(frozen=True)
class CopyrightMapper(MapperBase):
    """Copyright mapper."""

    id = "metadata.copyright"

    def map_value(self, src_record, ctx, logger):
        """Transform copyrights to free text."""
        src_metadata = src_record.get("metadata", {})
        # format: "© {holder} {year} ({material}), {url}" (ignore statement)
        copyrights = src_metadata.get("copyright", [])
        result_list = []

        for cp in copyrights:
            holder = (cp.get("holder") or "").strip()
            url = (cp.get("url") or "").strip()
            material = (cp.get("material") or "").strip()
            year = cp.get("year")
            year_s = str(year).strip() if year not in (None, "") else ""

            if not any([holder, url, year_s, material]):
                continue

            parts = []
            holder_year = " ".join(filter(None, [holder, year_s]))
            if material:
                holder_year = (
                    f"{holder_year} ({material})" if holder_year else f"({material})"
                )
            if holder_year:
                parts.append(holder_year)
            if url:
                parts.append(url)
            result_list.append("© " + ", ".join(parts))

        if not result_list:
            return None
        return "<br />".join(result_list)


@dataclass(frozen=True)
class LicensesMapper(MapperBase):
    """Licenses mapper."""

    id = "metadata.rights"

    def map_value(self, src_record, ctx, logger):
        """Map license values to RDM rights vocabulary IDs."""
        from cds_rdm.inspire_harvester.utils import search_vocabulary

        src_metadata = src_record.get("metadata", {})
        inspire_licenses = src_metadata.get("license", [])
        mapped = []
        for lic in inspire_licenses:
            license_str = lic.get("license", "")
            if not license_str:
                continue
            normalized = license_str.lower().strip().replace(" ", "-")
            result = search_vocabulary(normalized, "licenses", ctx, logger)
            if result and result.total == 1:
                hit = list(result.hits)[0]
                mapped.append({"id": hit["id"]})
            else:
                logger.info(
                    f"License '{license_str}' not found in vocabulary, "
                    f"assigning as custom. INSPIRE#{ctx.inspire_id}."
                )
                mapped.append({"title": {"en": license_str}})
        return mapped or None


@dataclass(frozen=True)
class DescriptionMapper(MapperBase):
    """Description mapper."""

    id = "metadata.description"

    def map_value(self, src_record, ctx, logger):
        """Mapping of abstracts."""
        src_metadata = src_record.get("metadata", {})
        abstracts = src_metadata.get("abstracts", [])
        for abstract in abstracts:
            source = abstract.get("source", "").lower()
            if source and source in ["arxiv", "cds"]:
                return abstract["value"]
        if abstracts:
            return abstracts[0]["value"]


@dataclass(frozen=True)
class AdditionalDescriptionsMapper(MapperBase):
    """Additional descriptions mapper."""

    id = "metadata.additional_descriptions"

    def map_value(self, src_record, ctx, logger):
        """Mapping of additional descriptions."""
        src_metadata = src_record.get("metadata", {})
        abstracts = src_metadata.get("abstracts", [])
        additional_descriptions = []

        if len(abstracts) > 1:
            seen_abstracts = [abstracts[0]["value"]]
            for x in abstracts[1:]:
                new_abstract = x["value"]
                if new_abstract not in seen_abstracts:
                    seen_abstracts.append(new_abstract)
                    additional_descriptions.append(
                        {"description": new_abstract, "type": {"id": "abstract"}}
                    )

        # TODO move it to book resource?
        book_series = src_metadata.get("book_series", [])
        for book in book_series:
            book_title = book.get("title")
            book_volume = book.get("volume")
            if book_title:
                additional_descriptions.append(
                    {"description": book_title, "type": {"id": "series-information"}}
                )
            if book_volume:
                additional_descriptions.append(
                    {"description": book_volume, "type": {"id": "series-information"}}
                )

        for note in src_metadata.get("public_notes", []):
            value = note.get("value")
            if value:
                additional_descriptions.append(
                    {"description": value, "type": {"id": "technical-info"}}
                )

        return additional_descriptions


def subject_key(value):
    """Case-insensitive subject identity (strip + casefold)."""
    return (value or "").strip().casefold()


def subject_item_key(item):
    """Case-insensitive subject identity for a subject dict."""
    return subject_key(item.get("subject"))


@dataclass(frozen=True)
class SubjectsMapper(MapperBase):
    """Subjects mapper."""

    id = "metadata.subjects"

    def map_value(self, src_record, ctx, logger):
        """Mapping of keywords to subjects."""
        src_metadata = src_record.get("metadata", {})
        keywords = src_metadata.get("keywords", [])
        mapped_subjects = []
        seen = set()
        for keyword in keywords:
            value = keyword.get("value")
            if not value:
                continue
            key = subject_key(value)
            if key in seen:
                continue
            seen.add(key)
            mapped_subjects.append({"subject": value})

        return mapped_subjects


@dataclass(frozen=True)
class LanguagesMapper(MapperBase):
    """Languages mapper."""

    id = "metadata.languages"

    def map_value(self, src_record, ctx, logger):
        """Mapping and converting of languages."""
        src_metadata = src_record.get("metadata", {})
        languages = src_metadata.get("languages", [])
        mapped_langs = []
        for lang in languages:
            try:
                language = pycountry.languages.get(alpha_2=lang.lower())

                if not language:
                    ctx.errors.append(
                        f"Language code does not exist. | details: lang={lang}"
                    )
                    return []
                mapped_langs.append({"id": language.alpha_3})
            except LookupError as e:
                ctx.errors.append(
                    f"Failed mapping language. | details: lang={lang}, error={e}"
                )
        return mapped_langs


@dataclass(frozen=True)
class WithdrawnMapper(MapperBase):
    """Reject withdrawn INSPIRE records."""

    id = "withdrawn"

    def map_value(self, src_record, ctx, logger):
        """Error if the INSPIRE withdrawn field is set."""
        if not (src_record.get("metadata") or {}).get("withdrawn"):
            return None
        ctx.errors.append(
            "Record is withdrawn on INSPIRE. "
            f"| details: cds_id={ctx.cds_rdm_id}"
        )
        return None
