# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""Output cleaners run after mappers merge into a record."""


class DedupAdditionalDescriptions:
    """Drop additional_descriptions that duplicate metadata.description."""

    id = "dedup-additional-descriptions"

    def clean(self, record, ctx, logger):
        """Remove additional_descriptions whose text matches the primary description."""
        metadata = record.get("metadata") or {}
        primary = metadata.get("description")
        additional = metadata.get("additional_descriptions")
        if not primary or not additional:
            return record

        primary_stripped = primary.strip()
        kept = []
        removed = 0
        for item in additional:
            description = item.get("description") or ""
            if description.strip() == primary_stripped:
                removed += 1
            else:
                kept.append(item)

        if removed:
            logger.info(
                "Removed duplicate additional descriptions. "
                f"| details: removed={removed}"
            )

        if kept:
            metadata["additional_descriptions"] = kept
        else:
            metadata.pop("additional_descriptions", None)
        return record


DEFAULT_CLEANERS = (DedupAdditionalDescriptions(),)
