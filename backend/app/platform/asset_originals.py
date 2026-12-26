"""File validation for project and task uploads, and verified original attachments."""

import hashlib
import json
import os
import re
import stat
import unicodedata
from io import BytesIO
from pathlib import Path, PureWindowsPath

from ..config import DATA_DIR
from . import service as s

UPLOAD_MAX = 128_000_000
# An explicit mapping keeps upload behavior independent of the host's file associations.
MEDIA = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".jsonl": "application/x-ndjson",
    ".geojson": "application/geo+json",
    ".srt": "application/x-subrip",
    ".vtt": "text/vtt",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}


def upload_limit(filename):
    media = MEDIA.get(Path(filename).suffix.lower(), "")
    return UPLOAD_MAX if media.startswith(("audio/", "video/")) else 10_000_000


PROJECT_HEADER = "HANGZHI-PROJECT/1\n"


def project_index(text):
    """Map portable relative names to character offsets in one immutable UTF-8 source."""
    if not text.startswith(PROJECT_HEADER):
        raise ValueError("invalid_project_header")
    offset = len(PROJECT_HEADER)
    files = {}
    while offset < len(text):
        marker = text.index("\n", offset, offset + 2048)
        record = json.loads(text[offset:marker])
        if not isinstance(record, list) or len(record) != 2:
            raise ValueError("invalid_project_entry")
        path, length = record
        if (
            not isinstance(path, str)
            or len(path) > 800
            or path in files
            or not all(valid_filename(part) and not part.startswith(".") for part in path.split("/"))
            or type(length) is not int
            or length < 0
            or len(files) >= 5000
        ):
            raise ValueError("invalid_project_entry")
        start = marker + 1
        end = start + length
        if text[end : end + 1] != "\n" or "\0" in text[start:end]:
            raise ValueError("invalid_project_body")
        files[path] = (start, end)
        offset = end + 1
    if not files:
        raise ValueError("empty_project")
    return files


def file_fields(filename, content, *, csv_encoding="utf-8"):
    suffix = Path(filename).suffix.lower()
    media = MEDIA.get(suffix)
    if not media:
        s.fail("unsupported_format", f"暂不支持文件「{filename}」的格式", 422)
    limit = upload_limit(filename)
    if not content or len(content) > limit:
        s.fail("input_too_large", f"「{filename}」不能为空，最大 {limit // 1_000_000} MB", 413)
    modality = media.split("/")[0]
    value = None
    if modality == "image":
        from PIL import Image

        try:
            with Image.open(BytesIO(content)) as image:
                if image.width * image.height > 25_000_000:
                    s.fail("image_too_large", "图片像素总数不能超过 2500 万", 413)
                image.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            s.fail("invalid_media", f"无法读取图片「{filename}」，请检查文件后重试", 422)
    elif modality not in {"audio", "video"}:
        modality = "structured" if suffix in {".json", ".jsonl", ".csv", ".xlsx", ".geojson"} else "text"
        if suffix not in {".pdf", ".docx", ".xlsx"}:
            if suffix == ".csv" and csv_encoding not in {"utf-8", "windows-1252"}:
                s.fail("unsupported_format", "CSV 仅支持 UTF-8 或 Windows-1252 编码", 422)
            legacy = suffix == ".csv" and csv_encoding == "windows-1252"
            if legacy:
                media += ";charset=windows-1252"
            try:
                value = content.decode("cp1252" if legacy else "utf-8-sig")
            except UnicodeDecodeError:
                s.fail("unsupported_format", f"无法读取「{filename}」，请另存为 UTF-8 后重试", 422)
            if suffix in {".json", ".geojson"}:
                try:
                    value = json.loads(value)
                    json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
                except (ValueError, RecursionError):
                    s.fail("invalid_json", f"「{filename}」的 JSON 格式或数值无效", 422)
            if filename.endswith(".project.txt") and value.startswith(PROJECT_HEADER):
                try:
                    project_index(value)
                except (ValueError, RecursionError):
                    s.fail("invalid_project", "项目文件清单或正文不完整，请重新选择项目文件夹。", 422)
                value = None  # The task and every revision reference just the frozen original.
            if legacy or len(content) > 1_900_000:
                value = None  # Read the verified file on demand instead of copying it into every snapshot.
    return {"modality": modality, "media_type": media, "content": value}


def original_path(project_id, sha256):
    if (
        not isinstance(project_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", project_id)
        or project_id.endswith(".")
        or PureWindowsPath(project_id).is_reserved()
        or not isinstance(sha256, str)
        or not re.fullmatch(r"[a-f0-9]{64}", sha256)
    ):
        s.fail("invalid_storage_ref", "原件存储标识无效", 409)
    local = DATA_DIR
    base = local / "knowledge-originals"
    project = base / project_id
    path = project / sha256
    if any(part.is_symlink() or part.is_junction() for part in (local, base, project, path)):
        s.fail("invalid_storage_ref", "原件存储路径不能包含链接", 409)
    return path


def valid_filename(name):
    return (
        isinstance(name, str)
        and 1 <= len(name) <= 255
        and not name.endswith((" ", "."))
        and not PureWindowsPath(name).is_reserved()
        and not any(c in '<>:"/\\|?*' or unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name)
    )


def _validate_metadata(metadata):
    if not isinstance(metadata, dict) or set(metadata) != {"filename", "sha256", "bytes"}:
        s.fail("invalid_original", "原件信息不完整", 409)
    if (
        not valid_filename(metadata["filename"])
        or type(metadata["bytes"]) is not int
        or metadata["bytes"] < 0
    ):
        s.fail("invalid_original", "原件文件名或大小无效", 409)


def _verified_file(project_id, metadata, *, uploaded_asset=None):
    _validate_metadata(metadata)
    if uploaded_asset is None:
        path = original_path(project_id, metadata["sha256"])
        # A frozen report references attachments by SHA-256. Only the administrator's
        # public package lives in the shared store. Never search another user project.
        if project_id != s.library.LIBRARY_ID and not path.exists():
            path = original_path(s.library.LIBRARY_ID, metadata["sha256"])
    else:
        path = s.asset_file(uploaded_asset)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            s.fail("invalid_storage_ref", "原件必须是普通文件", 409)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        stream = os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb")
        try:
            opened = os.fstat(stream.fileno())
            if (
                not os.path.samestat(info, opened)
                or opened.st_size != metadata["bytes"]
                or hashlib.file_digest(stream, "sha256").hexdigest() != metadata["sha256"]
            ):
                s.fail("original_changed", "原件完整性校验失败", 409)
            stream.seek(0)
            return stream
        except BaseException:
            stream.close()
            raise
    except FileNotFoundError:
        s.fail("original_not_found", "原件文件不存在", 404)
    except OSError:
        s.fail("original_unreadable", "原件文件无法读取", 409)


def _catalog_asset(asset_id, user, repository, *, write=False):
    asset = s.required("data_assets", asset_id, user, write=write, repository=repository)
    if asset.get("task_case_id"):
        s.fail("task_scoped_source", "任务专用资料须通过所属任务访问", 403)
    s.usable_asset(asset)
    return asset


def attach_original(asset_id, metadata, user, repository=None):
    """Bind one immutable attachment to a catalog asset after verifying the staged bytes."""
    repository = repository or s.repo
    asset = _catalog_asset(asset_id, user, repository, write=True)
    with _verified_file(asset["project_id"], metadata):
        pass
    with repository.transaction() as tx:
        asset = _catalog_asset(asset_id, user, tx, write=True)
        existing = s.original_file_metadata(asset)
        if existing is not None:
            if existing != metadata:
                s.fail("original_conflict", "此资料已登记其他原件", 409)
            return s.safe_asset(asset)
        updated = tx.put("data_assets", {**asset, "original_file": dict(metadata)})
        s.audit(tx, asset["project_id"], "data.original_attached", asset_id, user)
        return s.safe_asset(updated)


def open_original(asset_id, user, repository, *, pdf_preview=False):
    asset = _catalog_asset(asset_id, user, repository)
    metadata = s.original_file_metadata(asset)
    if metadata is None:
        s.fail("original_not_found", "此资料未登记可下载的原件", 404)
    uploaded = asset if asset.get("original_file") is None else None
    stream = _verified_file(asset["project_id"], metadata, uploaded_asset=uploaded)
    try:
        if pdf_preview:
            if not metadata["filename"].lower().endswith(".pdf") or stream.read(5) != b"%PDF-":
                s.fail("original_not_pdf", "此原件无法作为 PDF 在线打开，可下载原件。", 415)
            stream.seek(0)
        # Hashing a large original can overlap with revocation or a membership change.
        current = _catalog_asset(asset_id, user, repository)
        if s.original_file_metadata(current) != metadata:
            s.fail("original_changed", "原件登记已变化", 409)
        return stream, metadata
    except BaseException:
        stream.close()
        raise
