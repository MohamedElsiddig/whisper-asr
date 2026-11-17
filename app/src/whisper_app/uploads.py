"""Streaming multipart receiver: the file part goes straight to disk under /data in chunks.

Starlette's form parser spools file parts to a SpooledTemporaryFile in the container's /tmp (the image
layer), which is the wrong place for multi-GB uploads. Here the request body is parsed incrementally with
python-multipart and written directly into the uploads directory, with the size limit enforced while
streaming, an early reject on Content-Length, and a free-space check on the data volume.
"""
import os
import shutil
from dataclasses import dataclass, field

from python_multipart.multipart import MultipartParser, parse_options_header

from .ids import ulid

MAX_FIELDS = 50
MAX_FIELD_BYTES = 64 * 1024
DISK_FACTOR = 1.5               # need free >= size * 1.5 before accepting
DISK_RECHECK_BYTES = 256 << 20  # re-check free space every 256 MB while streaming (no Content-Length)


class UploadError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class ParsedUpload:
    fields: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)
    path: str | None = None
    filename: str = ""
    content_type: str | None = None
    size: int = 0
    extra: dict[str, tuple[str, int]] = field(default_factory=dict)    # extra file parts: name -> (path, size)


def _gb(n: float) -> str:
    """1.5 GB / 96 MB (MB below 1 GB, so "0.1 GB free, 0.1 GB needed" can't happen)."""
    return f"{n / (1 << 30):.1f} GB" if n >= 1 << 30 else f"{n / (1 << 20):.0f} MB"


def check_free_space(directory: str, needed: int) -> None:
    free = shutil.disk_usage(directory).free
    if free < needed * DISK_FACTOR:
        raise UploadError(507, f"not enough free space on the data volume: {_gb(free)} free, "
                               f"{_gb(needed * DISK_FACTOR)} needed")


async def receive_upload(request, dest_dir: str, max_bytes: int, file_field: str = "file",
                         extra_files: tuple[str, ...] = ()) -> ParsedUpload:
    """`extra_files`: names of further file parts to keep (P5 `file_others`), each under the same size cap; any other
    extra file part is skipped."""
    ctype, params = parse_options_header(request.headers.get("content-type", ""))
    if ctype != b"multipart/form-data" or b"boundary" not in params:
        raise UploadError(400, "expected multipart/form-data with a file field")
    cl = request.headers.get("content-length")
    if cl is not None and cl.isdigit():
        if int(cl) > max_bytes + (1 << 20):
            raise UploadError(413, f"file is larger than {max_bytes >> 20} MB")
        check_free_space(dest_dir, int(cl))

    out = ParsedUpload()
    state = {"headers": {}, "hname": b"", "hval": b"", "kind": None, "name": "", "buf": bytearray(), "fh": None,
             "since_check": 0}
    extra_fh: dict[str, object] = {}
    extra_size: dict[str, int] = {}
    tmp_path = os.path.join(dest_dir, f".upload-{ulid()}.part")

    def on_part_begin():
        state.update(headers={}, kind=None, name="", buf=bytearray())

    def on_header_field(data, start, end):
        state["hname"] += data[start:end]

    def on_header_value(data, start, end):
        state["hval"] += data[start:end]

    def on_header_end():
        state["headers"][state["hname"].strip().lower()] = state["hval"].strip()
        state["hname"], state["hval"] = b"", b""

    def on_headers_finished():
        _, disp = parse_options_header(state["headers"].get(b"content-disposition", b""))
        name = disp.get(b"name", b"").decode("utf-8", "replace")
        state["name"] = name
        if b"filename" in disp and name == file_field and out.path is None:
            out.filename = os.path.basename(disp[b"filename"].decode("utf-8", "replace"))
            out.content_type = state["headers"].get(b"content-type", b"").decode("latin-1") or None
            state["fh"] = open(tmp_path, "wb")
            out.path = tmp_path
            state["kind"] = "file"
        elif b"filename" in disp and name in extra_files and name not in extra_fh:
            state["kind"] = "extra"
            extra_fh[name] = open(f"{tmp_path}.{name}", "wb")
            extra_size[name] = 0
        elif b"filename" in disp:
            state["kind"] = "skip"          # other file parts are ignored
        else:
            if len(out.fields) >= MAX_FIELDS:
                raise UploadError(400, "too many form fields")
            state["kind"] = "field"

    def on_part_data(data, start, end):
        n = end - start
        if state["kind"] == "file":
            out.size += n
            if out.size > max_bytes:
                raise UploadError(413, f"file is larger than {max_bytes >> 20} MB")
            state["fh"].write(data[start:end])
            state["since_check"] += n
            if state["since_check"] >= DISK_RECHECK_BYTES:
                state["since_check"] = 0
                if shutil.disk_usage(dest_dir).free < DISK_RECHECK_BYTES * 2:
                    raise UploadError(507, "the data volume ran out of free space during the upload")
        elif state["kind"] == "extra":
            extra_size[state["name"]] += n
            if extra_size[state["name"]] > max_bytes:
                raise UploadError(413, f"{state['name']} is larger than {max_bytes >> 20} MB")
            extra_fh[state["name"]].write(data[start:end])
        elif state["kind"] == "field":
            state["buf"] += data[start:end]
            if len(state["buf"]) > MAX_FIELD_BYTES:
                raise UploadError(400, f"form field {state['name']!r} is too large")

    def on_part_end():
        if state["kind"] == "file":
            state["fh"].close()
            state["fh"] = None
        elif state["kind"] == "extra":
            extra_fh[state["name"]].close()
        elif state["kind"] == "field":
            value = state["buf"].decode("utf-8", "replace")
            out.fields.setdefault(state["name"], value)
            out.lists.setdefault(state["name"], []).append(value)

    parser = MultipartParser(params[b"boundary"], {
        "on_part_begin": on_part_begin, "on_header_field": on_header_field, "on_header_value": on_header_value,
        "on_header_end": on_header_end, "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data, "on_part_end": on_part_end})
    ok = False
    try:
        async for chunk in request.stream():
            parser.write(chunk)
        parser.finalize()
        if state["fh"] is not None:
            raise UploadError(400, "the upload ended before the file part was complete")
        if out.path is None:
            raise UploadError(422, f"missing '{file_field}' file field")
        if out.size == 0:
            raise UploadError(422, "file is empty")
        for name, fh in extra_fh.items():
            if fh.closed is False:
                raise UploadError(400, "the upload ended before the file part was complete")
            if extra_size[name] == 0:
                raise UploadError(422, f"{name} is empty")
            out.extra[name] = (f"{tmp_path}.{name}", extra_size[name])
        ok = True
    except (UploadError, OSError):
        raise
    except Exception as e:  # malformed body or client disconnect
        raise UploadError(400, f"malformed or interrupted upload: {type(e).__name__}: {e}") from e
    finally:
        if not ok:
            if state["fh"] is not None:
                state["fh"].close()
            for name, fh in extra_fh.items():
                fh.close()
                if os.path.exists(f"{tmp_path}.{name}"):
                    os.remove(f"{tmp_path}.{name}")
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    return out
