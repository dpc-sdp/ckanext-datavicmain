"""Tests for the ``maintain audit-filestore`` command."""

from __future__ import annotations

import os
import uuid

import pytest

import ckan.lib.uploader as uploader
import ckan.model as model

from ckanext.datavicmain.cli import maintain


@pytest.fixture
def clean_db(clean_db, migrate_db_for):
    migrate_db_for("files")


@pytest.fixture
def filestore(tmp_path, ckan_config, monkeypatch):
    """Point CKAN at an empty filestore for the duration of a test."""
    monkeypatch.setitem(ckan_config, "ckan.storage_path", str(tmp_path))
    return tmp_path


def _write(path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"data")
    return path


def _resource_file(resource_id: str) -> str:
    return _write(uploader.get_resource_uploader({}).get_path(resource_id))


def _uploaded_resource() -> str:
    package = model.Package(name=str(uuid.uuid4()))
    model.Session.add(package)
    model.Session.flush()
    resource = model.Resource(package_id=package.id, url="data.csv", url_type="upload")
    model.Session.add(resource)
    model.Session.commit()
    return resource.id


@pytest.mark.usefixtures("with_plugins", "clean_db")
class TestAuditFilestorePurge:
    def test_report_only_moves_nothing(self, cli, filestore):
        orphan = _resource_file(str(uuid.uuid4()))

        result = cli.invoke(maintain.maintain, ["audit-filestore"])

        assert not result.exit_code, result.output
        assert os.path.exists(orphan)
        assert not (filestore / "orphanage").exists()

    def test_moves_unreferenced_and_keeps_referenced(self, cli, filestore):
        referenced = _resource_file(_uploaded_resource())
        orphan = _resource_file(str(uuid.uuid4()))

        result = cli.invoke(maintain.maintain, ["audit-filestore", "--purge-orphanage"])

        assert not result.exit_code, result.output
        assert os.path.exists(referenced)
        assert not os.path.exists(orphan)
        assert os.path.exists(
            os.path.join(filestore, "orphanage", os.path.relpath(orphan, filestore))
        )

    def test_keeps_files_outside_known_directories(self, cli, filestore):
        logo = _write(os.path.join(filestore, "storage", "uploads", "admin", "logo.png"))

        result = cli.invoke(maintain.maintain, ["audit-filestore", "--purge-orphanage"])

        assert not result.exit_code, result.output
        assert os.path.exists(logo)

    def test_fails_without_storage_path(self, cli, ckan_config, monkeypatch):
        monkeypatch.setitem(ckan_config, "ckan.storage_path", "")

        result = cli.invoke(maintain.maintain, ["audit-filestore", "--purge-orphanage"])

        assert result.exit_code

    def test_keeps_image_used_only_in_a_page_revision(self, cli, filestore):
        from ckanext.pages.db import Page

        image = _write(
            os.path.join(filestore, "storage", "uploads", "page_images", "old.png")
        )
        unused = _write(
            os.path.join(filestore, "storage", "uploads", "page_images", "unused.png")
        )
        page = Page(
            name="about",
            title="About",
            content="<p>No image</p>",
            revisions={
                "2026-01-01 00:00:00": {
                    "content": '<img src="/uploads/page_images/old.png">'
                }
            },
        )
        model.Session.add(page)
        model.Session.commit()

        result = cli.invoke(maintain.maintain, ["audit-filestore", "--purge-orphanage"])

        assert not result.exit_code, result.output
        assert os.path.exists(image)
        assert not os.path.exists(unused)


class TestFilesStorageDirectory:
    def test_reads_directory_from_config(self, ckan_config, monkeypatch, tmp_path):
        monkeypatch.setitem(ckan_config, "ckan.storage_path", str(tmp_path))
        monkeypatch.setitem(
            ckan_config,
            "ckanext.files.storage.default.path",
            str(tmp_path / "storage" / "home_files"),
        )

        assert maintain._filestore_audit_files_storage_directory() == "storage/home_files"

    def test_ignores_directory_outside_the_filestore(
        self, ckan_config, monkeypatch, tmp_path
    ):
        monkeypatch.setitem(ckan_config, "ckan.storage_path", str(tmp_path / "filestore"))
        monkeypatch.setitem(
            ckan_config, "ckanext.files.storage.default.path", str(tmp_path / "elsewhere")
        )

        assert maintain._filestore_audit_files_storage_directory() == "storage/vic_home"
