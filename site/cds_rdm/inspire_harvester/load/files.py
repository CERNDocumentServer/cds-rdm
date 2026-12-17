# -*- coding: utf-8 -*-
#
# Copyright (C) 2026 CERN.
#
# CDS-RDM is free software; you can redistribute it and/or modify it under
# the terms of the MIT License; see LICENSE file for more details.

"""File synchronization module."""

import hashlib
import time
from dataclasses import dataclass
from io import BytesIO
from typing import List

import requests
from invenio_rdm_records.proxies import current_rdm_records_service
from invenio_records_resources.services.errors import FileKeyNotFoundError
from invenio_vocabularies.datastreams.errors import WriterError

from cds_rdm.inspire_harvester.load.draft import DraftLifecycleManager
from cds_rdm.inspire_harvester.transform.mappers.config import (
    INSPIRE_CORRECTION_MATERIALS,
)


@dataclass
class RetryConfig:
    """Configuration for file fetch retries."""

    max_retries: int = 3
    retry_delay: int = 60  # seconds; only applied on network exceptions


@dataclass
class FileChecksumsDiff:
    """Diff between existing and new file sets, keyed by checksum."""

    to_add: List[str]  # checksums of new files to upload
    to_delete: List[str]  # checksums of files to remove
    existing: List[str]


class FileSynchronizer:
    """Handles file I/O, diffing, uploading, and deletion for draft records."""

    def __init__(
        self,
        retry_config: RetryConfig = None,
        draft_lifecycle: DraftLifecycleManager = None,
        identity=None,
    ):
        """Constructor."""
        self.retry_config = retry_config or RetryConfig()
        self.draft_lifecycle = draft_lifecycle
        self.identity = identity

    def _populate_missing_checksums(self, files, logger):
        """Calculate checksums for incoming files that do not provide one."""
        for file_data in files.values():
            if file_data.get("checksum") is None:
                file_content = self.fetch(file_data.get("source_url"), logger)
                digest = hashlib.md5(
                    file_content.getvalue(), usedforsecurity=False
                ).hexdigest()
                file_data["checksum"] = f"md5:{digest}"

    @staticmethod
    def _existing_files_for_diff(record):
        """Return existing file entries with raw metadata for checksum diffing.

        ``record.to_dict()`` dumps file metadata through RDM's MetadataSchema,
        which drops ``source_url``. Read the FileRecord manager instead so
        harvester-managed files stay detectable.

        Each value is ``{"checksum": ..., "metadata": ...}`` (what
        ``compute_diff`` needs for add/delete and the source_url check).
        """
        entries = record._record.files.entries
        result = {}
        for key, file_record in entries.items():
            result[key] = {
                "checksum": file_record.file.checksum,
                "metadata": dict(file_record.metadata or {}),
            }
        return result

    def compute_diff(self, existing_files, new_files) -> FileChecksumsDiff:
        """Return the set difference between existing and new file checksums."""
        existing_checksums = [value["checksum"] for value in existing_files.values()]
        new_checksums = [value["checksum"] for value in new_files.values()]
        new_checksums_set = set(new_checksums)
        # Keep CDS supplemental files: only delete harvester uploads
        # (FilesMapper / _upload_file store metadata.source_url).
        to_delete = {
            value["checksum"]
            for value in existing_files.values()
            if value["checksum"] not in new_checksums_set
            and (value.get("metadata") or {}).get("source_url")
        }

        return FileChecksumsDiff(
            to_add=list(set(new_checksums) - set(existing_checksums)),
            to_delete=list(to_delete),
            existing=list(set(existing_checksums)),
        )

    def fetch(self, url, logger) -> BytesIO:
        """Fetch file content from URL.

        Raises WriterError after exhausting retries.
        """
        max_retries = self.retry_config.max_retries
        retry_delay = self.retry_config.retry_delay

        logger.debug(f"File URL: {url}")
        attempt = 0
        while attempt < max_retries:
            attempt += 1
            try:
                logger.debug(
                    f"Attempt {attempt}/{max_retries} - HEAD request to: {url}"
                )
                head = requests.head(url, allow_redirects=True)
                resolved_url = head.url
                logger.info(f"Get file, URL: {resolved_url}.")
                response = requests.get(resolved_url, stream=True)
                logger.debug(f"Response status code: {response.status_code}")
                if response.status_code == 200:
                    logger.debug("Success: File retrieved.")
                    return BytesIO(response.content)
                else:
                    logger.warning(
                        f"Retrieving file request failed. "
                        f"Attempt {attempt}/{max_retries} "
                        f"Error {response.status_code}."
                        f" URL: {resolved_url}."
                    )
            except Exception as e:
                logger.warning(
                    f"Attempt {attempt}/{max_retries} failed with exception: {e}"
                )
                logger.debug("Retrying in 1 minute...")
                time.sleep(retry_delay)

        logger.error(
            "Retrieving file request failed after max retries. "
            f"| details: max_retries={max_retries}, url={url}"
        )
        raise WriterError(
            "Could not fetch the INSPIRE file after repeated download failures. "
            f"| details: url={url}"
        )

    def check_files_should_update(self, record, incoming_record, logger):
        """Check if files should be updated."""
        if not record:
            return True
        existing_files = self._existing_files_for_diff(record)
        new_files = incoming_record["files"].get("entries", {})
        logger.info(
            f"Existing files count: {len(existing_files)},"
            f" New files count: {len(new_files)}"
        )

        self._populate_missing_checksums(new_files, logger)
        diff = self.compute_diff(existing_files, new_files)
        logger.debug(f"Existing files' checksums: {diff.existing}.")
        logger.debug(f"New files' checksums: {diff.to_add}.")
        should_update_files = bool(new_files) and bool(diff.to_add or diff.to_delete)

        return should_update_files

    def sync(self, draft, record, incoming_record, logger, import_files=True):
        """Sync files on a draft: delete removed files, upload added files."""
        existing_files = {}
        if not record:
            should_import_files = False
        else:
            should_import_files = (
                record
                and import_files
                and record.data.get("files", {}).get("enabled", False)
            )
            existing_files = self._existing_files_for_diff(record)
        if should_import_files:
            current_rdm_records_service.import_files(self.identity, draft.id)
            logger.debug(
                f"Imported files to {draft.id} from previous version: {record.id}"
            )

        new_files = incoming_record["files"].get("entries", {})
        diff = self.compute_diff(existing_files, new_files)
        should_update_files = bool(new_files) and bool(diff.to_add or diff.to_delete)
        if should_update_files:
            files_to_delete = [
                filename
                for filename, file_data in existing_files.items()
                if file_data["checksum"] in diff.to_delete
            ]
            self.draft_lifecycle.delete_files(draft.id, files_to_delete, logger)

            logger.info(f"{len(diff.to_delete)} files successfully deleted.")

            logger.debug("Creating new files")
            for key, file in new_files.items():
                if file["checksum"] in diff.to_add:
                    logger.debug(f"Processing new file: {key}")
                    inspire_url = file.get("source_url")
                    file_content = self.fetch(inspire_url, logger)
                    self._upload_file(draft, file, file_content, logger)
            logger.info(f"{len(new_files)} files successfully created.")
        self._set_default_preview(draft, logger)

    def _set_default_preview(self, draft, logger):
        """Set the draft's default preview from the files it now holds.

        Correction files (erratum/corrigendum/addendum, tagged in their
        description by the files mapper) are never the preview. Among the
        rest a PDF is preferred, else the first file. If every file is a
        correction the field is left unset.
        """
        service = current_rdm_records_service
        data = service.read_draft(self.identity, draft.id).to_dict()
        entries = data["files"].get("entries", {})

        candidates = [
            file_data
            for file_data in entries.values()
            if not any(
                term in ((file_data.get("metadata") or {}).get("description") or "").lower()
                for term in INSPIRE_CORRECTION_MATERIALS
            )
        ]
        if not candidates:
            return

        def _is_pdf(file_data):
            mimetype = (file_data.get("mimetype") or "").lower()
            return mimetype == "application/pdf" or file_data["key"].lower().endswith(
                ".pdf"
            )

        key = next((f for f in candidates if _is_pdf(f)), candidates[0])["key"]
        if data["files"].get("default_preview") == key:
            return
        data["files"]["default_preview"] = key
        service.update_draft(self.identity, draft.id, data)
        logger.debug(f"Default preview set. | details: key={key}")

    def _upload_file(self, draft, file_data, file_content, logger):
        """Initialize, upload, and commit a single file to the draft."""
        logger.debug(f"Filename: '{file_data['key']}'.")
        service = current_rdm_records_service
        inspire_checksum = file_data["checksum"]
        new_checksum = None

        try:
            if inspire_checksum is None:
                # this can happen when we get the file directly from arxiv.
                # unfortunately, arxiv does not expose checksums
                del file_data["checksum"]
            # Keep source_url in metadata (RDM drops the top-level field).
            file_data_to_init = {
                k: v for k, v in file_data.items() if k != "source_url"
            }
            source_url = file_data.get("source_url")
            if source_url:
                metadata = dict(file_data_to_init.get("metadata") or {})
                metadata.setdefault("source_url", source_url)
                file_data_to_init["metadata"] = metadata
            logger.debug(f"Filename: '{file_data['key']}' initializing.")
            service.draft_files.init_files(
                self.identity, draft.id, [file_data_to_init]
            )
            logger.debug(f"Filename: '{file_data['key']}' initialized successfully.")

            service.draft_files.set_file_content(
                self.identity, draft.id, file_data["key"], file_content
            )
            logger.debug(
                f"Filename: '{file_data['key']}' content set successfully. Commit file..."
            )

            result = service.draft_files.commit_file(
                self.identity, draft.id, file_data["key"]
            )
            new_checksum = result.data["checksum"]
            logger.debug(
                f"Filename: '{file_data['key']}' committed."
                f" File checksum: {result.data['checksum']}."
            )

            if inspire_checksum:
                assert inspire_checksum == new_checksum
        except AssertionError:
            logger.error(
                f"Files checksums don't match."
                f" Delete file: '{file_data['key']}' from draft."
            )
            service.draft_files.delete_file(self.identity, draft.id, file_data["key"])
            raise WriterError("File checksum mismatch.")
