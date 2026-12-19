import hashlib
import os
import subprocess
from io import BytesIO
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from backend.app import auth
from backend.app.platform import asset_originals as originals
from backend.app.platform import knowledge, service
from backend.app.platform.contracts import FILE_INDEX_MEDIA_TYPE
from backend.tests import test_v2_platform as fixtures
from backend.tests.test_v2_api_review import application
from backend.tests.test_v2_platform import ADMIN, OTHER, asset, project

db = fixtures.db


@pytest.fixture
def source(db, tmp_path, monkeypatch):
    monkeypatch.setattr(originals, "DATA_DIR", tmp_path / "deployment")
    row = asset(db, project(db))
    payload = b"sample,2025\n" * 150_000
    checksum = hashlib.sha256(payload).hexdigest()
    metadata = {"filename": "原始记录.csv", "sha256": checksum, "bytes": len(payload)}
    path = originals.original_path(row["project_id"], checksum)
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    return row, metadata, path


def test_idempotent_attachment_and_authorized_binary_download(db, source):
    row, meta, path = source
    app = application()
    url = "/api/v2/data-assets/" + row["id"] + "/original"
    with TestClient(app) as client:
        assert client.get(url).status_code == 404
        with pytest.raises(service.DomainError) as denied:
            originals.attach_original(row["id"], meta, OTHER, db)
        assert denied.value.status == 403
        for _ in range(2):
            assert originals.attach_original(row["id"], meta, ADMIN, db)["original_file"] == meta
        assert len(db.list("audits", row["project_id"], action="data.original_attached")) == 1
        with pytest.raises(service.DomainError) as conflict:
            originals.attach_original(row["id"], {**meta, "filename": "other.csv"}, ADMIN, db)
        assert conflict.value.code == "original_conflict"
        response = client.get(url)
        assert response.status_code == 200
        assert hashlib.sha256(response.content).hexdigest() == meta["sha256"]
        assert int(response.headers["content-length"]) == path.stat().st_size
        assert response.headers["content-type"] == "application/octet-stream"
        assert client.get(url, params={"disposition": "inline"}).status_code == 415
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-disposition"] == "attachment; filename*=UTF-8''" + quote(
            meta["filename"]
        )
        app.dependency_overrides[auth.get_current_user] = lambda: OTHER
        assert client.get(url).status_code == 403
        member = {**ADMIN, "role": "reviewer"}
        app.dependency_overrides[auth.get_current_user] = lambda: member
        assert client.get(url).status_code == 200
        with pytest.raises(service.DomainError) as denied:
            originals.attach_original(row["id"], meta, member, db)
        assert denied.value.status == 403
        app.dependency_overrides[auth.get_current_user] = lambda: {**member, "role": "requester"}
        assert client.get(url).status_code == 403


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"status": "revoked"}, 409),
        ({"expires_at": "2000-01-01T00:00:00+00:00"}, 409),
        ({"task_case_id": "case-1"}, 403),
    ],
)
def test_forbidden_assets_do_not_expose_originals(db, source, change, expected):
    row, meta, _ = source
    db.put("data_assets", {**row, **change, "original_file": meta})
    with TestClient(application()) as client:
        url = "/api/v2/data-assets/" + row["id"] + "/original"
        for disposition in ("attachment", "inline"):
            assert client.get(url, params={"disposition": disposition}).status_code == expected


def test_pdf_preview_and_download_serve_the_same_verified_original(db, source):
    row, _, _ = source
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = BytesIO()
    writer.write(buffer)
    payload = buffer.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    metadata = {"filename": "演示.PDF", "sha256": digest, "bytes": len(payload)}
    path = originals.original_path(row["project_id"], digest)
    path.write_bytes(payload)
    originals.attach_original(row["id"], metadata, ADMIN, db)
    app = application()
    url = "/api/v2/data-assets/" + row["id"] + "/original"
    with TestClient(app) as client:
        for disposition, mime in (("inline", "application/pdf"), ("attachment", "application/octet-stream")):
            response = client.get(url, params={"disposition": disposition})
            assert response.status_code == 200 and response.content == payload
            assert response.headers["content-type"] == mime
            assert response.headers["content-disposition"].startswith(disposition + ";")
            assert response.headers["x-content-type-options"] == "nosniff"
        with path.open("r+b") as stream:
            stream.write(b"X")
        assert client.get(url, params={"disposition": "inline"}).status_code == 409
        app.dependency_overrides[auth.get_current_user] = lambda: OTHER
        assert client.get(url, params={"disposition": "inline"}).status_code == 403


@pytest.mark.parametrize(
    ("filename", "title"),
    [("公开示例.PDF", "资料展示标题"), ("原始记录.csv", "表格标题"), ("a" * 150 + ".csv", "")],
)
def test_uploaded_file_is_searchable_and_downloads_with_its_original_name(
    db, tmp_path, monkeypatch, filename, title
):
    monkeypatch.setattr(service, "ASSET_DIR", tmp_path / "platform-assets")
    p = project(db)
    app = application()
    if filename.endswith(".PDF"):
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        buffer = BytesIO()
        writer.write(buffer)
        payload = buffer.getvalue()
    else:
        payload = "列名,值\r\n示例,1\r\n".encode("utf-8-sig")
    form = {
        "project_id": p["id"],
        "name": title,
        "source_id": "catalog-source",
        "provenance": "合成数据",
    }
    with TestClient(app) as client:

        def upload():
            return client.post(
                "/api/v2/upstream/data-assets/files", data=form, files={"file": (filename, payload)}
            )

        for denied in (OTHER, {**ADMIN, "role": "reviewer"}, {**ADMIN, "role": "requester"}):
            app.dependency_overrides[auth.get_current_user] = lambda denied=denied: denied
            assert upload().status_code == 403
        app.dependency_overrides[auth.get_current_user] = lambda: {**ADMIN, "role": "operator"}
        response = upload()
        assert response.status_code == 201, response.text
        row = response.json()
        assert row["original_file"] == {
            "filename": filename,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload),
        }
        assert "content_ref" not in row and row["name"] == (title or filename[:150])
        listing = client.get("/api/v2/bootstrap", params={"project_id": p["id"]}).json()["data_assets"]
        assert listing == [row]
        hits = client.post("/api/v2/knowledge/search", json={"project_id": p["id"], "query": filename}).json()
        assert [hit["id"] for hit in hits] == [row["id"]] and hits[0]["location"]["field"] == "metadata"
        url = f"/api/v2/data-assets/{row['id']}/original"
        download = client.get(url)
        assert download.status_code == 200 and download.content == payload
        assert download.headers["content-disposition"] == "attachment; filename*=UTF-8''" + quote(filename)
        preview = client.get(url, params={"disposition": "inline"})
        if filename.endswith(".PDF"):
            assert preview.status_code == 200 and preview.content == payload
            assert preview.headers["content-type"] == "application/pdf"
        else:
            assert preview.status_code == 415
        client.post(f"/api/v2/data-assets/{row['id']}/revoke").raise_for_status()
        assert client.get(url).status_code == 409


def test_inline_preview_rejects_non_pdf_bytes_even_with_pdf_filename(db, source):
    row, metadata, _ = source
    originals.attach_original(row["id"], {**metadata, "filename": "index.pdf"}, ADMIN, db)
    with TestClient(application()) as client:
        url = "/api/v2/data-assets/" + row["id"] + "/original"
        response = client.get(url, params={"disposition": "inline"})
        assert response.status_code == 415 and response.json()["detail"]["code"] == "original_not_pdf"
        assert client.get(url).status_code == 200


async def test_search_attached_original_matches_content_then_display_metadata(db, source):
    row, metadata, _ = source
    originals.attach_original(row["id"], metadata, ADMIN, db)
    query = {"project_id": row["project_id"]}
    (body_hit,) = await knowledge.search({**query, "query": "ALPHA"}, ADMIN)
    assert "field" not in body_hit["location"] and "Alpha" in body_hit["text"]
    (name_hit,) = await knowledge.search({**query, "query": row["name"].upper()}, ADMIN)
    assert name_hit["location"]["field"] == "metadata"
    stored = db.get("data_assets", row["id"])
    stored = db.put("data_assets", {**stored, "content": None})
    for value in (metadata["filename"], row["source_id"], row["name"]):
        (hit,) = await knowledge.search({**query, "query": value.swapcase()}, ADMIN)
        assert hit["id"] == row["id"] and hit["location"]["field"] == "metadata"
        assert value in hit["text"]
    db.put("data_assets", {**stored, "media_type": FILE_INDEX_MEDIA_TYPE, "content": {"title": "index-only"}})
    (index_hit,) = await knowledge.search({**query, "query": "index-only"}, ADMIN)
    assert index_hit["location"]["field"] == "metadata"


@pytest.mark.parametrize(
    "hidden", [{"task_case_id": "other-case"}, {"status": "revoked"}, {"expires_at": "2000-01-01T00:00:00Z"}]
)
async def test_original_search_respects_project_scope_and_source_availability(db, source, hidden):
    row, metadata, _ = source
    originals.attach_original(row["id"], metadata, ADMIN, db)
    stored = db.get("data_assets", row["id"])
    query = {"project_id": row["project_id"], "query": metadata["filename"]}
    with pytest.raises(service.DomainError) as denied:
        await knowledge.search(query, OTHER)
    assert denied.value.status == 403
    assert await knowledge.search({**query, "project_id": project(db)["id"]}, ADMIN) == []
    db.put("data_assets", {**stored, **hidden})
    assert await knowledge.search(query, ADMIN) == []


async def test_catalog_search_defaults_to_ordinary_and_primary_and_can_include_supplementary(db):
    p = project(db)
    query = {"project_id": p["id"], "query": "catalog-example"}
    ordinary, primary, supplement = [asset(db, p, content="catalog-example") for _ in range(3)]
    db.put("data_assets", {**primary, "case_library_role": "primary"})
    db.put("data_assets", {**supplement, "case_library_role": "supplementary"})
    asset(db, project(db), content="catalog-example")
    primary_ids = {ordinary["id"], primary["id"]}
    assert {hit["id"] for hit in await knowledge.search(query, ADMIN)} == primary_ids
    full_query = {**query, "include_supplementary": True}
    all_ids = {hit["id"] for hit in await knowledge.search(full_query, ADMIN)}
    assert all_ids == primary_ids | {supplement["id"]}
    with pytest.raises(service.DomainError) as denied:
        await knowledge.search(full_query, OTHER)
    assert denied.value.status == 403
    service.revoke_asset(supplement["id"], ADMIN, db)
    assert {hit["id"] for hit in await knowledge.search(full_query, ADMIN)} == primary_ids


def test_missing_and_corrupt_storage_fail_before_serving_bytes(db, source):
    row, meta, path = source
    originals.attach_original(row["id"], meta, ADMIN, db)
    with TestClient(application()) as client:
        url = "/api/v2/data-assets/" + row["id"] + "/original"
        with path.open("r+b") as stream:
            stream.write(b"X")
        response = client.get(url)
        assert response.status_code == 409 and response.json()["detail"]["code"] == "original_changed"
        path.unlink()
        assert client.get(url).status_code == 404


def test_rejects_unsafe_storage_identifiers_and_attachment_names(db, source):
    row, meta, _ = source
    for pid, digest in [("../other", meta["sha256"]), (row["project_id"], "../other")]:
        with pytest.raises(service.DomainError) as invalid:
            originals.original_path(pid, digest)
        assert invalid.value.code == "invalid_storage_ref"
    for name in ["../doc.pdf", r"folder\doc.pdf", "header\r\nvalue", "NUL.pdf"]:
        with pytest.raises(service.DomainError) as invalid:
            originals.attach_original(row["id"], {**meta, "filename": name}, ADMIN, db)
        assert invalid.value.code == "invalid_original"


def test_project_directory_link_is_rejected(db, source):
    row, meta, path = source
    parent = path.parent
    other = parent.with_name("other")
    parent.rename(other)
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/d", "/c", "mklink", "/J", str(parent), str(other)], check=True, capture_output=True
        )
    else:
        parent.symlink_to(other, target_is_directory=True)
    with pytest.raises(service.DomainError) as invalid:
        originals.attach_original(row["id"], meta, ADMIN, db)
    assert invalid.value.code == "invalid_storage_ref"


@pytest.mark.parametrize("legacy", [False, True])
def test_deployment_move_preserves_uploads_and_frozen_records(db, tmp_path, monkeypatch, legacy):
    from backend.app.platform import runtime
    from scripts.dm_business_migration import _check_asset

    p = project(db)
    home = tmp_path / "new-deployment" / "platform-assets"
    monkeypatch.setattr(service, "ASSET_DIR", home)
    raw = b"synthetic upload"
    item = service.create_asset(
        {
            "project_id": p["id"],
            "name": "test.txt",
            "modality": "text",
            "content": raw.decode(),
            "source_id": "fixture",
            "provenance": "fixture",
            "media_type": "text/plain",
        },
        ADMIN,
        db,
        file_data=raw,
        original_filename="test.txt",
    )
    assert item["content_ref"] == item["id"]
    if legacy:
        item["content_ref"] = "D:\\previous-install\\.local\\platform-assets\\" + item["id"]
        db.put("data_assets", item)
    home.rename(tmp_path / "moved")
    monkeypatch.setattr(service, "ASSET_DIR", tmp_path / "moved")
    service.verify_frozen_asset(item, db.get("data_assets", item["id"]))
    assert runtime._asset_bytes(item) == raw
    _check_asset(item, service.ASSET_DIR)
    with TestClient(application()) as client:
        for suffix in ("content", "original"):
            response = client.get(f"/api/v2/data-assets/{item['id']}/{suffix}")
            assert response.status_code == 200, response.text
            assert response.content == raw
    for bad in ("/outside/" + item["id"], "../platform-assets/" + item["id"], "f" * 32):
        with pytest.raises(service.DomainError, match="引用"):
            service.read_upload({**item, "content_ref": bad})
    path = service.asset_file(item)
    path.write_bytes(b"modified")
    with pytest.raises(runtime.TaskFailure, match="完整性"):
        runtime._asset_bytes(item)
    with pytest.raises(ValueError, match="校验"):
        _check_asset(item, service.ASSET_DIR)
    service.delete_project(p["id"], ADMIN, db)
    assert not path.exists()


def test_delete_project_removes_only_private_original(db, source):
    row, metadata, path = source
    originals.attach_original(row["id"], metadata, ADMIN, db)
    public = originals.original_path(service.library.LIBRARY_ID, metadata["sha256"])
    public.parent.mkdir(parents=True, exist_ok=True)
    public.write_bytes(path.read_bytes())
    service.delete_project(row["project_id"], ADMIN, db)
    assert not path.exists()
    assert public.is_file()
