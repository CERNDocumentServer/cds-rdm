# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""Compose mapper patches into a cleaned RDM record."""

from cds_rdm.inspire_harvester.transform.cleaners import DEFAULT_CLEANERS
from cds_rdm.inspire_harvester.transform.config import mapper_policy
from cds_rdm.inspire_harvester.utils import assert_unique_ids, deep_merge_all


class RecordComposer:
    """Single owner of: policy -> mappers -> patches -> merged record -> cleaned record."""

    def __init__(self, policy=mapper_policy, cleaners=DEFAULT_CLEANERS):
        """Initialize with mapper policy and output cleaners."""
        self.policy = policy
        self.cleaners = cleaners

    def compose(self, inspire_record, ctx, logger) -> dict:
        """Map, merge, and clean one RDM record for ``ctx.resource_type``."""
        mappers = self.policy.build_for(ctx.resource_type)
        assert_unique_ids(mappers)
        patches = [m.apply(inspire_record, ctx, logger) for m in mappers]
        record = deep_merge_all(patches)
        for cleaner in self.cleaners:
            record = cleaner.clean(record, ctx, logger)
        return record
