"""本地持久化商品图片：真实内容校验、Web 化处理、随机文件名与安全路径解析。

磁盘文件位于 MEDIA_ROOT/products/，数据库只保存相对路径（products/<random>.<ext>）。
对外 URL 为 MEDIA_URL_PREFIX 下的稳定相对路径，例如 /media/products/<random>.webp。
"""

from __future__ import annotations

import io
import os
import re
import secrets
import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import AppError, validation_error

MAX_IMAGE_DIMENSION = 1600
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_SIDE = 12_000

_EXT_CONTENT_TYPE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SAFE_RELATIVE_RE = re.compile(r"^products/[A-Za-z0-9_-]{1,80}\.(?:jpg|jpeg|png|webp)$")
_CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    extension: str
    content_type: str
    width: int
    height: int


def _too_large_error() -> AppError:
    settings = get_settings()
    max_mb = settings.media_max_upload_bytes / (1024 * 1024)
    label = f"{max_mb:.0f}MB" if max_mb >= 1 else f"{settings.media_max_upload_bytes} 字节"
    return AppError(
        "FILE_TOO_LARGE",
        f"图片大小不能超过 {label}",
        field="file",
        http_status=413,
    )


def _invalid_image(message: str = "仅支持 JPEG、JPG、PNG、WebP 格式的真实图片") -> AppError:
    return validation_error(message, field="file")


def read_upload_bytes(upload_file: UploadFile) -> bytes:
    """按配置上限分块读取上传内容，不信任 Content-Length。"""
    filename = upload_file.filename or ""
    if filename and (
        len(filename) > 255
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or filename.startswith(".")
        or "\x00" in filename
    ):
        raise validation_error("图片文件名不合法", field="file")
    settings = get_settings()
    limit = settings.media_max_upload_bytes
    chunks: list[bytes] = []
    total = 0
    stream = upload_file.file
    while True:
        chunk = stream.read(_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise _too_large_error()
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise validation_error("请选择要上传的图片文件", field="file")
    return data


def validate_upload_filename(filename: str | None, processed_extension: str) -> None:
    """上传文件名只用于判断扩展名是否合法，绝不用于磁盘路径。"""
    if not filename:
        return
    if "." not in filename:
        return
    suffix = "." + filename.rsplit(".", 1)[1].strip().lower()
    allowed = {".jpg": ".jpg", ".jpeg": ".jpg", ".png": ".png", ".webp": ".webp"}
    if suffix not in allowed:
        raise _invalid_image("图片文件扩展名不受支持，仅支持 JPEG、JPG、PNG、WebP")
    if allowed[suffix] != processed_extension:
        raise _invalid_image("图片内容与文件扩展名不一致")


def process_image(data: bytes, *, max_bytes: int | None = None) -> ProcessedImage:
    """用 Pillow 按真实内容识别、纠正方向、缩放并重编码为适合网页的图片。"""
    settings = get_settings()
    limit = max_bytes if max_bytes is not None else settings.media_max_upload_bytes
    if not data:
        raise validation_error("请选择要上传的图片文件", field="file")
    if len(data) > limit:
        raise _too_large_error()

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                image_format = (source.format or "").upper()
                if image_format not in ("JPEG", "PNG", "WEBP"):
                    raise _invalid_image("仅支持 JPEG、JPG、PNG、WebP 格式的图片")
                width, height = source.size
                if width < 1 or height < 1:
                    raise _invalid_image()
                if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                    raise _invalid_image("图片尺寸过大，请上传边长不超过 12000 像素的图片")
                source.load()
                oriented = ImageOps.exif_transpose(source)
    except AppError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _invalid_image()
    except (OSError, ValueError, SyntaxError):
        raise _invalid_image()
    except Exception as exc:  # noqa: BLE001 - 任何解码异常都视为非法图片，不泄漏细节
        raise _invalid_image() from exc

    try:
        if image_format == "JPEG":
            if oriented.mode in ("RGBA", "LA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            ):
                rgba = oriented.convert("RGBA")
                flattened = Image.new("RGB", rgba.size, (255, 255, 255))
                flattened.paste(rgba, mask=rgba.split()[-1])
                processed = flattened
            else:
                processed = oriented.convert("RGB")
        elif image_format == "PNG":
            has_alpha = oriented.mode in ("RGBA", "LA", "PA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            )
            processed = oriented.convert("RGBA" if has_alpha else "RGB")
        else:  # WEBP
            has_alpha = oriented.mode in ("RGBA", "LA", "PA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            )
            processed = oriented.convert("RGBA" if has_alpha else "RGB")

        if max(processed.size) > MAX_IMAGE_DIMENSION:
            processed.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION), Image.Resampling.LANCZOS)

        output = io.BytesIO()
        if image_format == "JPEG":
            processed.save(output, format="JPEG", quality=85, optimize=True, progressive=True)
            extension, content_type = ".jpg", "image/jpeg"
        elif image_format == "PNG":
            processed.save(output, format="PNG", optimize=True)
            extension, content_type = ".png", "image/png"
        else:
            processed.save(output, format="WEBP", quality=85, method=4)
            extension, content_type = ".webp", "image/webp"
        rendered = output.getvalue()
        width, height = processed.size
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _invalid_image() from exc

    if len(rendered) > limit:
        raise _too_large_error()
    return ProcessedImage(
        data=rendered,
        extension=extension,
        content_type=content_type,
        width=width,
        height=height,
    )


def ensure_media_root() -> Path:
    root = get_settings().media_root_path
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_product_image_file(processed: ProcessedImage) -> str:
    """把处理后的图片写入 MEDIA_ROOT/products/，返回相对路径。"""
    root = ensure_media_root()
    target_dir = root / "products"
    target_dir.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        filename = f"{secrets.token_hex(16)}{processed.extension}"
        relative = f"products/{filename}"
        final_path = target_dir / filename
        if final_path.exists():
            continue
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target_dir, prefix=".upload-", suffix=".part", delete=False
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(processed.data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, final_path)
            tmp_path = None
            return relative
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    raise AppError("INTERNAL_ERROR", "图片保存失败，请稍后重试", field="file")


def delete_media_file(relative_path: str) -> None:
    """仅用于数据库写入失败时清理刚保存的文件；不用于移除展示图片。"""
    root = ensure_media_root()
    candidate = (root / relative_path).resolve()
    if root not in candidate.parents:
        return
    try:
        candidate.unlink(missing_ok=True)
    except OSError:
        pass


def media_url_for_path(relative_path: str) -> str:
    prefix = get_settings().media_url_prefix
    clean = relative_path.lstrip("/")
    return f"{prefix}/{clean}"


def resolve_public_media_file(file_path: str) -> tuple[Path, str]:
    """校验对外媒体路径并解析为 MEDIA_ROOT 内的真实文件（只读）。"""
    if not isinstance(file_path, str) or not _SAFE_RELATIVE_RE.match(file_path):
        raise AppError("NOT_FOUND", "图片不存在")
    root = get_settings().media_root_path
    candidate = (root / file_path).resolve()
    if root not in candidate.parents or not candidate.is_file():
        raise AppError("NOT_FOUND", "图片不存在")
    content_type = _EXT_CONTENT_TYPE.get(candidate.suffix.lower(), "application/octet-stream")
    return candidate, content_type
