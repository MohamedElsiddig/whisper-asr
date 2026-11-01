#!/usr/bin/env python3
"""Tests for #49 — custom GGUF clean-up models from Hugging Face (`textcustom.py`, worker half).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

No network and no GPU: `textcustom.HTTP` is replaced by `FakeHub` (and `requests.Session` by a fake at the
transport seam), GGUF headers are synthetic bytes, and the load probe is patched or its child process is
faked (a vocab-only `Llama(...)` needs libcuda, which a plain `docker run` does not provide).
"""
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import models
import server
import textcustom
import textdownloader
import textmodels

REPO = "unsloth/Qwen3.5-4B-GGUF"
SHA40 = "7f3c1a2e4b5c6d7e8f9012345678901234567890"
SHA_B = "9a8b7c6d5e4f30211203f4e5d6c7b8a990817263"
SHA_Q4 = hashlib.sha256(b"q4-k-m-bytes").hexdigest()
SHA_BF16 = hashlib.sha256(b"bf16-bytes").hexdigest()
DATA_Q4 = b"q4-k-m-bytes"          # tiny bytes whose sha256 is SHA_Q4 (a real checksum, not a stub)
FILE_Q4 = "Qwen3.5-4B-Q4_K_M.gguf"
FILE_BF16 = "Qwen3.5-4B-BF16.gguf"



# ------------------------------------------------------------------------------------------------ fixtures


def _gstr(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def kv_string(key: str, value: str) -> bytes:
    return _gstr(key) + struct.pack("<I", textcustom._T_STRING) + _gstr(value)


def kv_uint32(key: str, value: int) -> bytes:
    return _gstr(key) + struct.pack("<I", textcustom._T_UINT32) + struct.pack("<I", value)


def kv_uint64(key: str, value: int) -> bytes:
    return _gstr(key) + struct.pack("<I", textcustom._T_UINT64) + struct.pack("<Q", value)


def kv_strings(key: str, values) -> bytes:
    out = _gstr(key) + struct.pack("<I", textcustom._T_ARRAY) + struct.pack("<I", textcustom._T_STRING)
    out += struct.pack("<Q", len(values))
    for value in values:
        out += _gstr(value)
    return out


def kv_floats(key: str, values) -> bytes:
    out = _gstr(key) + struct.pack("<I", textcustom._T_ARRAY) + struct.pack("<I", textcustom._T_FLOAT32)
    out += struct.pack("<Q", len(values))
    for value in values:
        out += struct.pack("<f", value)
    return out


def kv_nested_array(key: str, depth: int) -> bytes:
    """An array nested `depth` levels deep, ending in one uint8 element (S1: the recursion is capped)."""
    body = _gstr(key) + struct.pack("<I", textcustom._T_ARRAY)
    body += (struct.pack("<I", textcustom._T_ARRAY) + struct.pack("<Q", 1)) * max(0, depth - 1)
    body += struct.pack("<I", textcustom._T_UINT8) + struct.pack("<Q", 1) + b"\x00"
    return body


def gguf(*pairs, version=3, magic=b"GGUF", n_kv=None, n_tensors=291):
    body = b"".join(pairs)
    count = len(pairs) if n_kv is None else n_kv
    return (magic + struct.pack("<I", version) + struct.pack("<Q", n_tensors)
            + struct.pack("<Q", count) + body)


def header_bytes(arch="qwen35", context=262144, extra=()):
    """A KV block of the shape the Hub's Qwen3.5 files carry (tokenizer arrays included, skipped)."""
    pairs = [kv_string("general.architecture", arch), kv_string("general.name", "Qwen3.5-4B"),
             *((kv_uint32(f"{arch}.context_length", context),) if context is not None else ()),
             kv_strings("tokenizer.ggml.tokens", ["hello", "world", "ünïcode"]),
             kv_floats("tokenizer.ggml.scores", [0.0, -1.5, 2.25]),
             *extra]
    return gguf(*pairs)


HEADER_Q4 = header_bytes()


def range_of(data: bytes):
    """`open_range(start, length)` over a byte string, recording every request."""
    calls = []

    def fetch(start, length):
        calls.append((start, length))
        return data[start:start + length]

    fetch.calls = calls
    return fetch


def tree_file(path, size, sha=None, kind="file"):
    row = {"type": kind, "path": path, "size": size}
    if sha:
        row["lfs"] = {"oid": sha, "size": size}
    return row


class FakeHub:
    """The two calls `textcustom.Http` makes. `error` makes both raise (an unreachable machine)."""

    def __init__(self, meta=None, tree=None, headers=None, meta_status=200, tree_status=200, error=None):
        self.meta = meta if meta is not None else {
            "sha": SHA40, "cardData": {"license": "apache-2.0"}, "tags": ["license:apache-2.0"]}
        self.tree = tree if tree is not None else [
            tree_file(FILE_Q4, 2_740_937_888, SHA_Q4),
            tree_file(FILE_BF16, 17_900_000_000, SHA_BF16),
        ]
        self.headers = headers if headers is not None else {
            FILE_Q4: HEADER_Q4, FILE_BF16: header_bytes(arch="qwen35", context=262144)}
        self.meta_status = meta_status
        self.tree_status = tree_status
        self.error = error
        self.json_calls = []
        self.range_calls = []

    def get_json(self, url):
        self.json_calls.append(url)
        if self.error is not None:
            raise self.error
        if "/tree/" in url:
            return self.tree_status, self.tree
        return self.meta_status, self.meta

    def get_range(self, url, start, length):
        self.range_calls.append((unquote(url), start, length))
        name = unquote(url.rsplit("/", 1)[-1])
        data = self.headers.get(name, b"")
        return data[start:start + length]


class FakeTransport:
    """`open(url) -> (total, chunks)` for the downloader; keyed by the unquoted file name."""

    def __init__(self, files, chunk=64, delay=0.0, fail_after=None):
        self.files = files
        self.chunk = chunk
        self.delay = delay
        self.fail_after = fail_after
        self.closed = False
        self.opened = []

    def open(self, url):
        self.opened.append(url)
        name = unquote(url.rsplit("/", 1)[-1])
        data = self.files[name]

        def chunks():
            for sent, i in enumerate(range(0, len(data), self.chunk)):
                if self.fail_after is not None and sent >= self.fail_after:
                    raise OSError("connection reset by peer")
                if self.closed:
                    raise OSError("the stream was closed")
                if self.delay:
                    time.sleep(self.delay)
                yield data[i:i + self.chunk]

        return len(data), chunks()

    def close(self):
        self.closed = True


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def entry(model_id=None, file=FILE_Q4, size=1028, sha=SHA_Q4, **extra):
    model_id = model_id or textcustom.make_id(file, sha)
    row = {
        "id": model_id, "repo": REPO, "repo_url": f"https://huggingface.co/{REPO}",
        "revision": SHA40, "requested_revision": "main", "file": file, "size_bytes": size,
        "sha256": sha, "arch": "qwen35", "context_length": 262144, "quant": textcustom.quant_of(file),
        "licence": "apache-2.0", "licence_name": None, "licence_url": None,
        "added_at": "2026-10-28T10:00:00Z", "licence_ack_at": "2026-10-28T10:00:00Z", "measured": None,
    }
    row.update(extra)
    return row


def put(*rows):
    """Write entries straight into the store (setup only: no Hub, no locks to observe)."""
    textcustom._write(list(rows))


def write_store(root, rows, extra=None):
    payload = {"version": 1, "models": rows}
    payload.update(extra or {})
    (Path(root) / textcustom.STORE_NAME).write_text(json.dumps(payload), encoding="utf-8")


def sparse(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    os.truncate(path, size)


class StoreCase(unittest.TestCase):
    """A fresh `TEXT_MODELS_DIR` per test, with every cap back at its default and no HTTP."""

    ENV = ("TEXT_CUSTOM_MAX_FILE_MB", "TEXT_CUSTOM_TOTAL_MB", "TEXT_CUSTOM_MAX_MODELS",
           "TEXT_SUPPORTED_ARCHES")

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="text-custom-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patcher = patch.dict(os.environ, {"TEXT_MODELS_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in self.ENV:
            os.environ.pop(name, None)
        self.hub = FakeHub()
        patcher = patch.object(textcustom, "HTTP", self.hub)
        patcher.start()
        self.addCleanup(patcher.stop)

    def use(self, hub):
        """Point the module at another fake Hub for the rest of this test (the latest one wins)."""
        self.hub = hub
        patcher = patch.object(textcustom, "HTTP", hub)
        patcher.start()
        self.addCleanup(patcher.stop)
        return hub

    def store(self):
        return json.loads((Path(self.root) / textcustom.STORE_NAME).read_text())


# ------------------------------------------------------------------------------------------------ the arch table


def llama_lib_path():
    """This image's `libllama.so`, found from the installed `llama_cpp` package (never a hardcoded path).

    `find_spec` only *finds* the package: it does not import the extension, so this works in a container
    without libcuda. Returns None when `llama_cpp` is not installed at all.
    """
    spec = importlib.util.find_spec("llama_cpp")
    for location in (spec.submodule_search_locations or ()) if spec is not None else ():
        for candidate in (Path(location) / "lib" / "libllama.so", Path(location) / "libllama.so"):
            if candidate.is_file():
                return candidate
    return None


def arch_literals(path):
    """`(literals, data)`: the contiguous `LLM_ARCH_NAMES` run in this image's libllama.so.

    The arch names are stored as one run of null-terminated strings between `unknown` (the fallback
    `llm_arch_name()` returns) and `general.type` (the first metadata key after them).
    """
    data = Path(path).read_bytes()
    start = data.find(b"\x00unknown\x00")
    end = data.find(b"\x00general.type\x00")
    if start < 0 or end <= start:
        raise AssertionError("could not locate the LLM_ARCH_NAMES run in libllama.so")
    tokens = [token.decode("utf-8", "replace") for token in data[start + 1:end].split(b"\x00") if token]
    return [token for token in tokens if token != "unknown" and not token.startswith("(")], data


class ArchTableTest(unittest.TestCase):
    """C1: the table must be **this image's** table, or the add-time gate refuses a loadable model."""

    def setUp(self):
        if importlib.util.find_spec("llama_cpp") is None:
            self.skipTest("llama_cpp is not installed in this environment")
        self.lib = llama_lib_path()
        self.assertIsNotNone(self.lib, "llama_cpp is installed but its libllama.so was not found")

    def test_the_table_equals_the_library(self):
        literals, data = arch_literals(self.lib)
        merged = set(textcustom.MERGED_ARCHITECTURES)
        self.assertEqual(len(literals), 148)                      # the contiguous run in this build
        self.assertEqual(len(textcustom.SUPPORTED_ARCHITECTURES),
                         len(set(textcustom.SUPPORTED_ARCHITECTURES)))   # no duplicate row
        self.assertEqual(set(textcustom.SUPPORTED_ARCHITECTURES) - merged, set(literals))
        # the five the linker folded into a longer string really are there, and really are folded
        self.assertFalse(merged & set(literals))
        for name in merged:
            at = data.find(name.encode() + b"\x00")
            self.assertGreater(at, 0, name)
            self.assertNotEqual(data[at - 1:at], b"\x00", f"{name} should be a suffix of a longer string")
            # self-proving: the arch's own model class exists in this build (so the name is a real arch,
            # not a typo that the table would happily accept)
            self.assertIsNotNone(re.search(rb"llama_model_" + re.escape(name.encode()), data), name)

    def test_the_reviewers_examples_are_all_supported(self):
        for name in ("gemma4", "gemma4-assistant", "mistral3", "mistral4", "ernie4_5", "hunyuan-moe",
                     "minimax-m2", "seed_oss", "plamo3", "qwen3next", "deepseek4", "nemotron_h",
                     "falcon-h1", "qwen", "qwen2", "bert", "rwkv7", "llama", "qwen35"):
            self.assertTrue(textcustom.arch_supported(name), name)
        # ... and the one the reviewer proved absent is gone
        self.assertNotIn("mllama", textcustom.SUPPORTED_ARCHITECTURES)
        self.assertNotIn("unknown", textcustom.SUPPORTED_ARCHITECTURES)
        self.assertFalse(textcustom.arch_supported("mllama"))


# ------------------------------------------------------------------------------------------------ repo


class ParseRepoTest(unittest.TestCase):
    """49b: a repository id, a huggingface.co address or a `/tree/<rev>` link — never a file URL."""

    def test_accepted(self):
        cases = {
            "unsloth/Qwen3.5-4B-GGUF": ("unsloth/Qwen3.5-4B-GGUF", None),
            "  unsloth/Qwen3.5-4B-GGUF  ": ("unsloth/Qwen3.5-4B-GGUF", None),
            "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF": ("unsloth/Qwen3.5-4B-GGUF", None),
            "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/": ("unsloth/Qwen3.5-4B-GGUF", None),
            "http://huggingface.co/unsloth/Qwen3.5-4B-GGUF": ("unsloth/Qwen3.5-4B-GGUF", None),
            "https://www.huggingface.co/unsloth/Qwen3.5-4B-GGUF": ("unsloth/Qwen3.5-4B-GGUF", None),
            "huggingface.co/unsloth/Qwen3.5-4B-GGUF": ("unsloth/Qwen3.5-4B-GGUF", None),
            "unsloth/Qwen3.5-4B-GGUF.git": ("unsloth/Qwen3.5-4B-GGUF", None),
            "owner/name/tree/main": ("owner/name", "main"),
            "https://huggingface.co/owner/name/tree/main": ("owner/name", "main"),
            "https://huggingface.co/owner/name/tree/refs/pr/3": ("owner/name", "refs/pr/3"),
            "https://huggingface.co/owner/name/tree/" + SHA40: ("owner/name", SHA40),
            "https://huggingface.co/owner/name?tab=files#readme": ("owner/name", None),
        }
        for value, expected in cases.items():
            self.assertEqual(textcustom.parse_repo(value), expected, value)

    def test_a_file_link_is_refused_with_its_own_sentence(self):
        for value in ("https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/x.gguf",
                      "https://huggingface.co/owner/name/resolve/main/Q4_K_M.gguf",
                      "https://huggingface.co/owner/name/blob/main/Q4_K_M.gguf",
                      "https://huggingface.co/owner/name/resolve/main/x.gguf?download=true",
                      "owner/name/Qwen3.5-4B-Q4_K_M.gguf",
                      "owner/Qwen3.5-4B.gguf"):
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.parse_repo(value)
            self.assertEqual(caught.exception.status_code, 422, value)
            self.assertEqual(caught.exception.code, "file_url", value)
            self.assertEqual(caught.exception.message,
                             "That's a file link. Open the repository page and paste its address instead.")

    def test_another_host_is_refused_with_its_own_sentence(self):
        for value in ("https://modelscope.cn/models/Qwen/Qwen3.5-4B-GGUF",
                      "https://example.com/owner/name",
                      "https://huggingface.co.evil.example/owner/name",
                      "ftp://huggingface.co/owner/name",
                      "https://cdn-lfs.huggingface.co/owner/name"):
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.parse_repo(value)
            self.assertEqual(caught.exception.code, "host", value)
            self.assertEqual(caught.exception.message,
                             "That link isn't on huggingface.co — paste an owner/name or a huggingface.co "
                             "address.")

    def test_malformed_is_the_repository_sentence(self):
        for value in ("", "   ", None, 7, "owner", "owner/", "/name", "owner/name/extra",
                      "../etc/passwd", "owner/../name", "owner/name/tree", "owner/name/tree/",
                      "owner/name/tree/..", ".hidden/name", "a/b/c/d"):
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.parse_repo(value)
            self.assertEqual(caught.exception.code, "bad_repo", value)
            self.assertEqual(caught.exception.message,
                             "That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.")

    def test_parsing_fetches_nothing(self):
        hub = FakeHub()
        with patch.object(textcustom, "HTTP", hub):
            with self.assertRaises(textcustom.CustomError):
                textcustom.parse_repo("https://huggingface.co/owner/name/resolve/main/x.gguf")
        self.assertEqual(hub.json_calls, [])
        self.assertEqual(hub.range_calls, [])


# ------------------------------------------------------------------------------------------------ file names


class FileNameTest(unittest.TestCase):
    """W6: a remote file name is a path here, so it is checked before it is ever used as one."""

    def test_accepted_and_refused(self):
        for name in ("a.gguf", "Qwen3.5-4B-Q4_K_M.gguf", "a.GGUF", "Q4/a.gguf", "a b.gguf",
                     "x" * 100 + ".gguf"):
            self.assertTrue(textcustom.valid_file_name(name), name)
        for name in ("", None, 7, "/a.gguf", "../a.gguf", "a/../b.gguf", "./a.gguf", "a/", "a.txt",
                     "a.gguf/", "a\\b.gguf", "a\x00.gguf", "a\n.gguf", "a/./b.gguf",
                     "x" * 200 + ".gguf"):
            self.assertFalse(textcustom.valid_file_name(name), repr(name))

    def test_the_tree_is_filtered(self):
        hub = FakeHub(tree=[tree_file("../evil.gguf", 10, SHA_Q4),
                            tree_file("/abs.gguf", 10, SHA_Q4),
                            tree_file(FILE_Q4, 10, SHA_Q4)])
        with patch.object(textcustom, "HTTP", hub):
            names = [row["name"] for row in textcustom.inspect(REPO)["files"]]
        self.assertEqual(names, [FILE_Q4])

    def test_an_entry_with_a_bad_file_name_is_ignored(self):
        write_store(self.root_store(), [entry(file="../../etc/passwd.gguf"), entry()])
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            rows = textcustom.entries()
        self.assertEqual([row["file"] for row in rows], [FILE_Q4])

    def root_store(self):
        root = tempfile.mkdtemp(prefix="text-custom-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        patcher = patch.dict(os.environ, {"TEXT_MODELS_DIR": root})
        patcher.start()
        self.addCleanup(patcher.stop)
        return root


# ------------------------------------------------------------------------------------------------ gguf header


class GgufHeaderTest(unittest.TestCase):
    """The KV block reader: arch-prefixed keys, bounded reads, and `None` when the bytes are not a header."""

    def test_reads_the_architecture_and_its_own_context_length(self):
        data = header_bytes(arch="qwen35", context=262144)
        self.assertEqual(textcustom.read_gguf_header(range_of(data)),
                         {"arch": "qwen35", "context_length": 262144, "type": None})

    def test_a_foreign_prefix_is_not_this_models_context(self):
        """`qwen2.context_length` in a gemma3 file is another model's number, not this one's."""
        data = gguf(kv_string("general.architecture", "gemma3"),
                    kv_uint32("qwen2.context_length", 999),
                    kv_uint32("gemma3.context_length", 8192))
        self.assertEqual(textcustom.read_gguf_header(range_of(data)),
                         {"arch": "gemma3", "context_length": 8192, "type": None})

    def test_uint64_context_and_tokenizer_arrays_are_handled(self):
        data = gguf(kv_string("general.architecture", "llama"),
                    kv_strings("tokenizer.ggml.tokens", ["a"] * 500),
                    kv_floats("tokenizer.ggml.scores", [0.5] * 500),
                    kv_uint64("llama.context_length", 131072))
        self.assertEqual(textcustom.read_gguf_header(range_of(data)),
                         {"arch": "llama", "context_length": 131072, "type": None})

    def test_general_type_is_read(self):
        """D3: `clip` is a real architecture, so the file's own `general.type` is what tells them apart."""
        for kind in ("mmproj", "model", "adapter", "vocab"):
            data = gguf(kv_string("general.architecture", "clip"), kv_string("general.type", kind),
                        kv_uint32("clip.context_length", 4096))
            self.assertEqual(textcustom.read_gguf_header(range_of(data)),
                             {"arch": "clip", "context_length": 4096, "type": kind}, kind)
        # a type written after the context length is still found (the loop does not stop too early)
        data = gguf(kv_string("general.architecture", "clip"),
                    kv_uint32("clip.context_length", 4096),
                    kv_string("general.type", "mmproj"),
                    n_kv=3)
        self.assertEqual(textcustom.read_gguf_header(range_of(data))["type"], "mmproj")

    def test_no_context_keeps_it_null(self):
        data = gguf(kv_string("general.architecture", "llama"), kv_string("general.name", "x"))
        self.assertEqual(textcustom.read_gguf_header(range_of(data)),
                         {"arch": "llama", "context_length": None, "type": None})

    def test_wrong_magic_version_or_missing_arch_is_none(self):
        good = header_bytes()
        self.assertIsNone(textcustom.read_gguf_header(range_of(b"XXXX" + good[4:])))
        # W8: only GGUF v2/v3 are read — v1 uses 32-bit counts/lengths and is refused, not misparsed
        for version in (0, 1, 4, 99, 0xFFFFFFFF):
            self.assertIsNone(textcustom.read_gguf_header(range_of(gguf(version=version))), version)
        self.assertIsNone(textcustom.read_gguf_header(range_of(gguf(kv_uint32("llama.context_length", 8)))))
        self.assertIsNone(textcustom.read_gguf_header(range_of(b"")))
        self.assertIsNone(textcustom.read_gguf_header(range_of(b"GGUF")))
        self.assertIsNone(textcustom.read_gguf_header(range_of(gguf(kv_uint32("general.architecture", 1)))))

    def test_a_truncated_header_is_none(self):
        """A cut inside the value being read is a malformed header, never a short number."""
        data = gguf(kv_string("general.architecture", "llama"), kv_uint32("llama.context_length", 4096))
        self.assertEqual(textcustom.read_gguf_header(range_of(data))["context_length"], 4096)
        self.assertIsNone(textcustom.read_gguf_header(range_of(data[:-2])))
        self.assertIsNone(textcustom.read_gguf_header(range_of(data[:24])))

    def test_the_budget_bounds_what_is_fetched(self):
        data = header_bytes()
        fetch = range_of(data)
        self.assertEqual(textcustom.read_gguf_header(fetch, budget=192),
                         {"arch": "qwen35", "context_length": 262144, "type": None})
        self.assertLessEqual(sum(length for _start, length in fetch.calls), 192)
        # too small to even read `general.architecture`: an honest None, never a fabricated arch
        self.assertIsNone(textcustom.read_gguf_header(range_of(data), budget=16))
        self.assertIsNone(textcustom.read_gguf_header(range_of(data), budget=64))

    def test_the_default_budget_is_two_mib(self):
        """S4: 12 files x 8 MiB was up to 96 MiB of ranged reads for one inspect."""
        self.assertEqual(textcustom.DEFAULT_HEADER_BUDGET, 2 * 1024 * 1024)

    def test_a_broken_transport_is_none_not_an_exception(self):
        def fetch(_start, _length):
            raise OSError("connection reset by peer")

        self.assertIsNone(textcustom.read_gguf_header(fetch))

    def test_skip_does_not_fetch_a_fixed_size_array(self):
        """A tensor-sized array is a position jump: the fetch stays in the kilobytes, not the array's size."""
        head = gguf(kv_string("general.architecture", "llama"),
                    _gstr("llama.tensor_meta") + struct.pack("<I", textcustom._T_ARRAY)
                    + struct.pack("<I", textcustom._T_UINT8) + struct.pack("<Q", 5_000_000),
                    n_kv=3)
        far = len(head) + 5_000_000
        tail = kv_uint32("llama.context_length", 4096) + bytes(256)
        calls = []

        def fetch(start, length):
            calls.append((start, length))
            if start < len(head):
                return (head + bytes(8))[start:start + length]
            offset = start - far
            return tail[offset:offset + length] if offset >= 0 else b""

        self.assertEqual(textcustom.read_gguf_header(fetch),
                         {"arch": "llama", "context_length": 4096, "type": None})
        self.assertLess(sum(length for _start, length in calls), 300_000)

    def test_nested_arrays_are_capped(self):
        """S1: a handcrafted 10-level array must not recurse without a bound."""
        fine = gguf(kv_string("general.architecture", "llama"), kv_nested_array("llama.x", 3),
                    kv_uint32("llama.context_length", 4096), n_kv=3)
        self.assertEqual(textcustom.read_gguf_header(range_of(fine))["context_length"], 4096)
        deep = gguf(kv_string("general.architecture", "llama"), kv_nested_array("llama.x", 12),
                    kv_uint32("llama.context_length", 4096), n_kv=3)
        self.assertIsNone(textcustom.read_gguf_header(range_of(deep)))


# ------------------------------------------------------------------------------------------------ caps


class CapsTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: [os.environ.pop(n, None) for n in StoreCase.ENV])

    def test_defaults_and_sentences(self):
        caps = textcustom.caps()
        self.assertEqual(caps, {"max_file_mb": 12 * 1024, "total_mb": 24 * 1024, "max_models": 5})
        self.assertEqual(textcustom.TOO_BIG.format(gb=textcustom._cap_size(caps["max_file_mb"])),
                         "Too big for one file — the limit is 12 GB.")
        self.assertEqual(textcustom.CAP_MODELS.format(n=5, model=textcustom._models_word(5)),
                         "You can add up to 5 custom models — remove one first.")
        self.assertEqual(textcustom.CAP_MODELS.format(n=1, model=textcustom._models_word(1)),
                         "You can add up to 1 custom model — remove one first.")
        self.assertEqual(textcustom.CAP_BYTES.format(used=textcustom._cap_size(24 * 1024),
                                                     total=textcustom._cap_size(24 * 1024)),
                         "Custom models are using 24 GB of 24 GB — remove one to add another.")

    def test_a_small_cap_is_printed_honestly(self):
        """D1: a 1 MB cap used to read `0 GB`."""
        self.assertEqual(textcustom._cap_size(1), "1 MB")
        self.assertEqual(textcustom._cap_size(512), "512 MB")
        self.assertEqual(textcustom._cap_size(1023), "1023 MB")
        self.assertEqual(textcustom._cap_size(1024), "1 GB")
        self.assertEqual(textcustom._cap_size(1536), "1.5 GB")
        self.assertEqual(textcustom._cap_size(12 * 1024), "12 GB")          # the approved sentence
        self.assertEqual(textcustom._cap_size(24 * 1024), "24 GB")
        self.assertEqual(textcustom.TOO_BIG.format(gb=textcustom._cap_size(1)),
                         "Too big for one file — the limit is 1 MB.")
        self.assertEqual(textcustom.CAP_BYTES.format(used=textcustom._cap_size(1536),
                                                     total=textcustom._cap_size(2048)),
                         "Custom models are using 1.5 GB of 2 GB — remove one to add another.")

    def test_env_overrides_and_junk(self):
        os.environ.update({"TEXT_CUSTOM_MAX_FILE_MB": "2048", "TEXT_CUSTOM_TOTAL_MB": "4096",
                           "TEXT_CUSTOM_MAX_MODELS": "2"})
        self.assertEqual(textcustom.caps(), {"max_file_mb": 2048, "total_mb": 4096, "max_models": 2})
        # compose forwards the three names as empty strings when the owner leaves them unset
        os.environ.update({"TEXT_CUSTOM_MAX_FILE_MB": "", "TEXT_CUSTOM_TOTAL_MB": " ",
                           "TEXT_CUSTOM_MAX_MODELS": ""})
        self.assertEqual(textcustom.caps(), {"max_file_mb": 12 * 1024, "total_mb": 24 * 1024,
                                             "max_models": 5})
        textcustom._warned.clear()
        os.environ.update({"TEXT_CUSTOM_TOTAL_MB": "lots", "TEXT_CUSTOM_MAX_MODELS": "-3"})
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            caps = textcustom.caps()
        self.assertEqual((caps["total_mb"], caps["max_models"]), (24 * 1024, 5))

    def test_the_arch_override(self):
        self.assertTrue(textcustom.arch_supported("qwen35"))
        self.assertTrue(textcustom.arch_supported("LLAMA"))     # normalised
        self.assertTrue(textcustom.arch_supported(None))       # unknown: no claim either way
        self.assertFalse(textcustom.arch_supported("nope9000"))
        os.environ["TEXT_SUPPORTED_ARCHES"] = " llama , gemma3 "
        self.assertEqual(textcustom.supported_architectures(), {"llama", "gemma3"})
        self.assertFalse(textcustom.arch_supported("qwen2"))
        self.assertTrue(textcustom.arch_supported("gemma3"))

    def test_quant_from_the_file_name(self):
        self.assertEqual(textcustom.quant_of("Qwen3.5-4B-Q4_K_M.gguf"), "Q4_K_M")
        self.assertEqual(textcustom.quant_of("Qwen3.5-9B-BF16.gguf"), "BF16")
        self.assertEqual(textcustom.quant_of("gemma-3-4b-it-IQ4_XS.gguf"), "IQ4_XS")
        self.assertEqual(textcustom.quant_of("model.gguf"), "")


# ------------------------------------------------------------------------------------------------ probe


def launcher_with(folder, mode: str = "", loading_s: str = "0.1") -> str:
    """A `llama-server` stand-in that always runs the fake in `mode` (the probe's child env is an allowlist,
    so the fake's FAKE_* knobs cannot ride in the environment: they are baked into the launcher)."""
    import stat
    import sys
    path = Path(folder) / f"llama-server-{mode or 'ok'}"
    fake = Path(__file__).with_name("fake_llama_server.py")
    path.write_text(f'#!/bin/sh\nFAKE_LLAMA_MODE={mode} FAKE_LLAMA_LOADING_S={loading_s} '
                    f'exec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class ProbeTest(unittest.TestCase):
    """L13: the probe starts the image's `llama-server` CPU-only on the file; the fake stands in for it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="probe-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def use(self, mode="", **kw):
        patcher = patch.dict(os.environ, {"LLAMA_SERVER_BIN": launcher_with(self.tmp, mode, **kw)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_healthy_file_is_ok(self):
        self.use()
        self.assertEqual(textcustom.probe_load("/models/text/x.gguf"), ("ok", "ok"))

    def test_the_probe_runs_without_a_gpu_and_stops_its_child(self):
        self.use()
        seen = {}
        import llamaserver
        original = llamaserver.LlamaServer.start

        def spy(server):
            seen["args"], seen["env"] = list(server.args), server._child_env()
            original(server)
            seen["pid"] = server.pid()

        with patch.object(llamaserver.LlamaServer, "start", spy):
            self.assertEqual(textcustom.probe_load("/x.gguf")[0], "ok")
        self.assertIn("-ngl", seen["args"])
        self.assertEqual(seen["args"][seen["args"].index("-ngl") + 1], "0")
        self.assertEqual(seen["env"]["CUDA_VISIBLE_DEVICES"], "")
        self.assertFalse(Path(f"/proc/{seen['pid']}").exists() and
                         "State:\tZ" not in Path(f"/proc/{seen['pid']}/status").read_text(),
                         "the probe child must not outlive the probe")

    def test_a_refusal_names_the_reason(self):
        self.use("exit_load_error")
        status, reason = textcustom.probe_load("/models/text/x.gguf")
        self.assertEqual(status, "refused")
        self.assertIn("fake failure to load the model", reason)

    def test_a_signal_exit_or_an_unrecognised_exit_never_deletes_the_download(self):
        """Review W1: only llama.cpp's own load-error words are a verdict about the file."""
        for mode in ("kill_on_start", "exit_silent", "oom_on_start"):
            with self.subTest(mode=mode):
                self.use(mode)
                status, reason = textcustom.probe_load("/x.gguf")
                self.assertEqual(status, "refused" if mode == "oom_on_start" else "unavailable", reason)

    def test_the_reason_is_the_informative_line_not_the_last_one(self):
        self.use("exit_load_error")
        status, reason = textcustom.probe_load("/x.gguf")
        self.assertEqual(status, "refused")
        self.assertIn("error loading model", reason)

    def test_a_timeout_is_no_answer(self):
        """A slow probe never deletes a verified download and never claims support either way."""
        self.use("never_ready")
        status, reason = textcustom.probe_load("/x.gguf", timeout=1)
        self.assertEqual(status, "unavailable")
        self.assertIn("did not answer", reason)

    def test_a_missing_binary_is_unavailable_not_a_refusal(self):
        """A worker without llama.cpp cannot load anything, so a good file must not be thrown away."""
        with patch.dict(os.environ, {"LLAMA_SERVER_BIN": os.path.join(self.tmp, "nope")}):
            status, reason = textcustom.probe_load("/x.gguf")
        self.assertEqual(status, "unavailable")
        self.assertIn("no llama-server binary", reason)


class VerifyLoadableTest(StoreCase):
    """`verify_loadable` is the only place a downloaded file is asked of the real llama.cpp (W4/W5)."""

    def test_a_builtin_row_is_never_probed(self):
        known = textmodels.get("text-qwen3.5-2b-q4")
        sparse(textmodels.path(known.id), known.size_bytes)
        with patch.object(textcustom, "probe_load", side_effect=AssertionError("must not probe")):
            textcustom.verify_loadable(known.id)          # no raise, no probe

    def test_a_refusal_on_a_supported_arch_is_about_the_file(self):
        """The table knows qwen35, so "update the worker" would be false: the file is what was refused."""
        row = entry()
        put(row)
        sparse(textmodels.path(row["id"]), 1028)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("refused", "bad magic")):
            with self.assertRaises(textcustom.LoadRefused) as caught:
                textcustom.verify_loadable(row["id"])
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "arch"))
        self.assertEqual(caught.exception.message,
                         "This worker's llama.cpp could not load Qwen3.5-4B-Q4_K_M.gguf — try another "
                         "quant, or update the worker.")
        self.assertIn("bad magic", caught.exception.detail)
        # W4: the verdict is on the entry (with the table's opinion), so the row stops being offered
        stored = textcustom.entries()[0]
        self.assertEqual(stored["load_refused"]["reason"], "bad magic")
        self.assertTrue(stored["load_refused"]["at"])
        self.assertEqual((stored["load_refused"]["arch"], stored["load_refused"]["arch_supported"]),
                         ("qwen35", True))
        known = textmodels.get(row["id"])
        self.assertEqual(known.blocked_reason, caught.exception.message)
        self.assertFalse(textmodels.models_info(8188)[-1]["allowed"])

    def test_a_refusal_on_an_unknown_arch_names_the_arch(self):
        row = entry(arch="nope9000")
        put(row)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("refused", "unsupported arch")):
            with self.assertRaises(textcustom.LoadRefused) as caught:
                textcustom.verify_loadable(row["id"])
        self.assertEqual(caught.exception.message,
                         "This worker's llama.cpp does not support nope9000 — update the worker.")
        self.assertFalse(textcustom.entries()[0]["load_refused"]["arch_supported"])

    def test_a_refusal_is_stale_once_the_worker_supports_the_arch(self):
        """W4 reversed direction: an old table's verdict must not block a worker that can now load it."""
        os.environ["TEXT_SUPPORTED_ARCHES"] = "llama"            # an older worker without qwen35
        row = entry()
        put(row)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("refused", "unknown architecture")):
            with self.assertRaises(textcustom.LoadRefused):
                textcustom.verify_loadable(row["id"])
        self.assertFalse(textcustom.entries()[0]["load_refused"]["arch_supported"])
        self.assertEqual(textmodels.get(row["id"]).blocked_reason,
                         "This worker's llama.cpp does not support qwen35 — update the worker.")
        # ... the upgrade: this worker supports qwen35 again, so the old verdict is ignored
        os.environ.pop("TEXT_SUPPORTED_ARCHES")
        self.assertIsNone(textmodels.get(row["id"]).blocked_reason)
        sparse(textmodels.path(row["id"]), 1028)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
            textcustom.verify_loadable(row["id"])               # a retry re-probes ...
        self.assertNotIn("load_refused", textcustom.entries()[0])   # ... and clears the record

    def test_a_refusal_without_a_header_never_names_the_stem_as_an_arch(self):
        """W5: `Qwen3.5-4B-Q4_K_M` is a file, not an architecture."""
        row = entry(arch=None)
        put(row)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("refused", "metadata is broken")):
            with self.assertRaises(textcustom.LoadRefused) as caught:
                textcustom.verify_loadable(row["id"])
        self.assertEqual(caught.exception.message,
                         "This worker's llama.cpp could not load Qwen3.5-4B-Q4_K_M.gguf — try another "
                         "quant, or update the worker.")
        self.assertNotIn("Qwen3.5-4B-Q4_K_M —", caught.exception.message)
        self.assertEqual(textmodels.get(row["id"]).blocked_reason, caught.exception.message)

    def test_a_good_probe_clears_an_earlier_refusal(self):
        row = entry(load_refused={"at": "2026-10-28T09:00:00Z", "reason": "old"})
        put(row)
        self.assertIsNotNone(textmodels.get(row["id"]).blocked_reason)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
            textcustom.verify_loadable(row["id"])
        self.assertNotIn("load_refused", textcustom.entries()[0])
        self.assertIsNone(textmodels.get(row["id"]).blocked_reason)

    def test_an_unavailable_probe_records_nothing(self):
        row = entry()
        put(row)
        with patch.object(textcustom, "probe_load", lambda *a, **k: ("unavailable", "timed out")):
            textcustom.verify_loadable(row["id"])
        self.assertNotIn("load_refused", textcustom.entries()[0])
        self.assertIsNone(textmodels.get(row["id"]).blocked_reason)


# ------------------------------------------------------------------------------------------------ the store


class StoreTest(StoreCase):
    def test_a_corrupt_store_reads_as_empty_and_never_raises(self):
        (Path(self.root) / textcustom.STORE_NAME).write_text("{not json", encoding="utf-8")
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            self.assertEqual(textcustom.entries(), [])
        self.assertEqual(textcustom.custom_models(), [])
        self.assertEqual(list(textmodels.registry()), list(textmodels.MODELS))     # built-ins only
        # ... and it can be written again (one honest log line, then a usable store)
        row = entry()
        put(row)
        self.assertEqual([r["id"] for r in textcustom.entries()], [row["id"]])

    def test_unknown_keys_and_order_are_preserved(self):
        path = Path(self.root) / textcustom.STORE_NAME
        path.write_text(json.dumps({"version": 1, "models": [], "owner_note": "keep me",
                                    "custom_keys": {"a": 1}}), encoding="utf-8")
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        textcustom.add({"repo": REPO, "file": FILE_Q4, "revision": SHA40, "licence_ack": True})
        raw = self.store()
        self.assertEqual((raw["owner_note"], raw["custom_keys"]), ("keep me", {"a": 1}))
        self.assertEqual(raw["version"], 1)

    def test_a_write_is_atomic_and_leaves_no_temp_file(self):
        put(entry())
        self.assertEqual([p.name for p in Path(self.root).iterdir()], [textcustom.STORE_NAME])

    def test_an_unwritable_volume_is_the_volume_sentence(self):
        with patch.object(textcustom.os, "fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(textcustom.CustomError) as caught:
                put(entry())
        self.assertEqual(caught.exception.status_code, 500)
        self.assertEqual(caught.exception.code, "volume")
        self.assertEqual(caught.exception.message, textcustom.VOLUME)
        self.assertEqual(textcustom.VOLUME,
                         "Custom models need a writable worker volume — check TEXT_MODELS_DIR.")

    def test_ids_are_stable_and_safe_as_directory_names(self):
        first = textcustom.make_id(FILE_Q4, SHA_Q4)
        self.assertEqual(first, textcustom.make_id(FILE_Q4, SHA_Q4))
        self.assertRegex(first, textcustom.ID_RE)
        self.assertRegex(textcustom.make_id("weird name (v2)!.gguf", SHA_Q4), textcustom.ID_RE)
        self.assertRegex(textcustom.make_id("....gguf", SHA_Q4), textcustom.ID_RE)
        self.assertNotEqual(first, textcustom.make_id(FILE_BF16, SHA_BF16))
        self.assertNotEqual(first, textcustom.make_id(FILE_Q4, "0" * 64))

    def test_an_entry_with_an_unsafe_id_is_ignored(self):
        write_store(self.root, [entry(model_id="../../etc/passwd"), entry(model_id="custom-ok-abcd1234")])
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            rows = textcustom.entries()
        self.assertEqual([row["id"] for row in rows], ["custom-ok-abcd1234"])

    def test_incomplete_entries_are_ignored(self):
        write_store(self.root, [{"id": "custom-x-abcd1234", "file": "a.gguf", "sha256": SHA_Q4},
                                {"id": "custom-y-abcd1234", "size_bytes": 10},
                                "not a row"])
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            self.assertEqual(textcustom.entries(), [])

    def test_an_entry_without_a_pinned_revision_is_ignored(self):
        """S2: without a commit the downloader would silently follow `main` (49f is the whole point)."""
        good = entry()
        for revision in (None, "", "main", "v1", "7f3c1a2", SHA40[:39], "z" * 40):
            write_store(self.root, [dict(entry(), revision=revision)])
            with self.assertLogs("asr-api.textcustom", level="WARNING"):
                self.assertEqual(textcustom.entries(), [], revision)
        write_store(self.root, [good])
        self.assertEqual([row["id"] for row in textcustom.entries()], [good["id"]])

    def test_the_store_cache_sees_a_rewrite_without_a_new_mtime(self):
        put(entry())
        self.assertEqual(len(textcustom.custom_models()), 1)
        put()
        self.assertEqual(textcustom.custom_models(), [])


# ------------------------------------------------------------------------------------------------ rows


class RowTest(StoreCase):
    def test_a_custom_row_is_merged_and_never_invents_a_peak(self):
        row = entry()
        put(row)
        known = textmodels.get(row["id"])
        self.assertTrue(known.custom)
        self.assertEqual(known.group, "custom")
        self.assertEqual(known.revision, SHA40)
        self.assertEqual((known.arch, known.context_length), ("qwen35", 262144))
        self.assertTrue(known.vram_unknown and known.vram_estimated)
        self.assertEqual(known.suggest_min_total_mb, 0)
        # W3: the file's own size is the honest lower bound the band gate uses (1028 bytes -> 1 MB)
        self.assertEqual(known.base_mb, 1)
        self.assertEqual(textmodels.min_total_mb(row["id"]), 1)
        big = entry(file="Big-Q4_K_M.gguf", sha=SHA_BF16, size=5 * 1024 * 1024 * 1024)
        put(row, big)
        self.assertEqual(textmodels.min_total_mb(big["id"]), 5 * 1024)
        self.assertFalse(textmodels.allowed(big["id"], 4096))     # a 5 GB model on a 4 GB card
        self.assertEqual(known.files, ((FILE_Q4, 1028, SHA_Q4),))
        self.assertEqual(known.label, "Qwen3.5-4B-Q4_K_M")
        self.assertEqual(known.quant, "Q4_K_M")
        # built-ins first, then the custom row; the custom id resolves through the same registry
        self.assertEqual(textmodels.ids()[:5], list(textmodels.MODELS))
        self.assertEqual(textmodels.ids()[5:], [row["id"], big["id"]])
        self.assertIn(row["id"], textmodels.registry())
        self.assertIsNone(textmodels.max_fitting_n_ctx(row["id"], 65536))

    def test_a_row_whose_architecture_is_unknown_to_this_worker_says_so(self):
        row = entry(file="nope.gguf", sha=SHA_BF16, arch="nope9000")
        put(row)
        self.assertEqual(textmodels.get(row["id"]).blocked_reason,
                         "This worker's llama.cpp does not support nope9000 — update the worker.")

    def test_usage_and_the_custom_block(self):
        row = entry(size=2 * 1024 * 1024)
        put(row)
        sparse(textmodels.folder(row["id"]) / FILE_Q4, 2 * 1024 * 1024)
        block = textcustom.custom_block()
        self.assertEqual(set(block), {"supported", "used_mb", "total_mb", "models", "max_models",
                                      "max_file_mb", "free_disk_mb", "supported_architectures"})
        self.assertEqual((block["used_mb"], block["total_mb"], block["models"], block["max_models"]),
                         (2, 24 * 1024, 1, 5))
        self.assertTrue(block["supported"])
        self.assertIn("qwen35", block["supported_architectures"])
        self.assertIsInstance(block["free_disk_mb"], int)
        # a `.part` of a download already occupies the volume: it counts against the budget
        (textmodels.folder(row["id"]) / (FILE_Q4 + ".part")).write_bytes(b"x" * (1024 * 1024))
        self.assertEqual(textcustom.usage_mb(), 3)


class SweepTest(StoreCase):
    def test_partials_are_removed_and_real_files_kept(self):
        keep = Path(self.root) / "text-qwen3.5-2b-q4" / "Qwen3.5-2B-Q4_K_M.gguf"
        sparse(keep, 10)
        part = keep.with_suffix(".gguf.part")
        part.write_bytes(b"half")
        nested = Path(self.root) / "custom-x-abcd1234" / "a.gguf.part"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(b"half")
        self.assertEqual(textmodels.sweep_partials(), 2)
        self.assertTrue(keep.exists())
        self.assertFalse(part.exists())
        self.assertFalse(nested.exists())
        self.assertEqual(textmodels.sweep_partials(), 0)          # idempotent


# ------------------------------------------------------------------------------------------------ inspect


class InspectTest(StoreCase):
    def test_the_repository_is_listed_with_its_caps(self):
        out = textcustom.inspect(REPO)
        self.assertEqual(out["repo"], REPO)
        self.assertEqual(out["repo_url"], f"https://huggingface.co/{REPO}")
        self.assertEqual((out["revision"], out["revision_short"], out["requested_revision"]),
                         (SHA40, SHA40[:7], "main"))
        self.assertEqual(out["source"], "hf")
        self.assertEqual(out["licence"], {"id": "apache-2.0", "name": None, "url": None, "named": True})
        self.assertTrue(out["arch_supported"])
        self.assertIn(f"/api/models/{REPO}/revision/main", self.hub.json_calls[0])
        self.assertIn(f"/tree/{SHA40}", self.hub.json_calls[1])      # listed at the pinned commit
        self.assertEqual(out["disk"]["total_mb"], 24 * 1024)         # the cap, not free space
        self.assertEqual((out["disk"]["models"], out["disk"]["max_models"], out["disk"]["max_file_mb"]),
                         (0, 5, 12 * 1024))
        self.assertEqual(len(out["files"]), 2)
        q4, bf16 = out["files"]
        self.assertEqual(q4["name"], FILE_Q4)
        self.assertEqual((q4["quant"], q4["arch"], q4["context"], q4["single"], q4["header_read"]),
                         ("Q4_K_M", "qwen35", 262144, True, True))
        self.assertEqual(q4["sha256"], SHA_Q4)
        self.assertEqual(q4["id"], textcustom.make_id(FILE_Q4, SHA_Q4))
        self.assertFalse(q4["installed"])
        self.assertIsNone(q4["blocked_code"])
        self.assertIsNone(q4["blocked_reason"])
        self.assertEqual(bf16["blocked_code"], "cap_file")
        self.assertEqual(bf16["blocked_reason"], "Too big for one file — the limit is 12 GB.")
        # the header is read with a bounded range request, never the whole file
        self.assertTrue(self.hub.range_calls)
        self.assertTrue(all(length <= textcustom.DEFAULT_HEADER_BUDGET
                            for _url, _start, length in self.hub.range_calls))

    def test_a_tree_link_names_the_revision_to_ask_for(self):
        out = textcustom.inspect(f"https://huggingface.co/{REPO}/tree/v2.1")
        self.assertEqual(out["requested_revision"], "v2.1")
        self.assertIn("/revision/v2.1", self.hub.json_calls[0])
        self.assertIn(f"/tree/{SHA40}", self.hub.json_calls[1])

    def test_a_vision_projector_is_not_offered_as_a_text_model(self):
        """D3: `mmproj-*.gguf` carries `general.architecture: clip` (a real arch), so it needs its own gate."""
        self.hub.tree = [tree_file("Qwen2.5-VL-3B-Q4_K_M.gguf", 100, SHA_Q4),
                         tree_file("mmproj-F16.gguf", 200, SHA_BF16)]
        self.hub.headers = {"Qwen2.5-VL-3B-Q4_K_M.gguf": header_bytes(arch="qwen2", context=32768),
                            "mmproj-F16.gguf": header_bytes(arch="clip", context=None)}
        out = textcustom.inspect(REPO)
        model, projector = out["files"]
        self.assertIsNone(model["blocked_code"])
        self.assertIsNone(model["blocked_reason"])
        self.assertEqual((projector["arch"], projector["blocked_code"]), ("clip", "not_model"))
        self.assertEqual(projector["blocked_reason"],
                         "That file is a vision projector, not a text model — pick the model's own GGUF.")

    def test_a_projector_is_caught_by_its_type_even_with_an_odd_name(self):
        self.hub.tree = [tree_file("image-encoder-F16.gguf", 200, SHA_BF16)]
        self.hub.headers = {"image-encoder-F16.gguf": gguf(kv_string("general.architecture", "clip"),
                                                           kv_string("general.type", "mmproj"))}
        row = textcustom.inspect(REPO)["files"][0]
        self.assertEqual((row["blocked_code"], row["arch"]), ("not_model", "clip"))

    def test_another_kind_of_gguf_is_refused_with_its_own_sentence(self):
        self.hub.tree = [tree_file("adapter-F16.gguf", 200, SHA_BF16)]
        self.hub.headers = {"adapter-F16.gguf": gguf(kv_string("general.architecture", "llama"),
                                                     kv_string("general.type", "adapter"))}
        row = textcustom.inspect(REPO)["files"][0]
        self.assertEqual(row["blocked_code"], "not_model")
        self.assertEqual(row["blocked_reason"],
                         "That file isn't a text model — pick the model's own GGUF.")

    def test_a_split_file_is_one_blocked_row(self):
        self.hub.tree = [tree_file("Model-00001-of-00002.gguf", 100, SHA_Q4),
                         tree_file("Model-00002-of-00002.gguf", 200, SHA_BF16)]
        self.hub.headers = {}
        out = textcustom.inspect(REPO)
        self.assertEqual(len(out["files"]), 1)
        row = out["files"][0]
        self.assertEqual((row["name"], row["size"], row["single"]), ("Model-00001-of-00002.gguf", 300, False))
        self.assertEqual(row["blocked_code"], "split")
        self.assertEqual(row["blocked_reason"],
                         "Split (multi-part) GGUFs aren't supported yet — pick a single-file quant.")
        self.assertFalse(row["header_read"])
        self.assertEqual(self.hub.range_calls, [])                    # a blocked row is not read

    def test_a_file_without_a_checksum_is_refused(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028)]                    # no lfs: a git sha1, not a sha256
        out = textcustom.inspect(REPO)
        row = out["files"][0]
        self.assertIsNone(row["sha256"])
        self.assertIsNone(row["id"])
        self.assertEqual(row["blocked_code"], "no_sha")
        self.assertEqual(row["blocked_reason"],
                         "Hugging Face doesn't publish a checksum for this file, so it can't be verified.")

    def test_an_unsupported_architecture_blocks_the_row(self):
        self.hub.tree = [tree_file("Mystery-Q4_K_M.gguf", 1028, SHA_Q4)]
        self.hub.headers = {"Mystery-Q4_K_M.gguf": header_bytes(arch="nope9000")}
        out = textcustom.inspect(REPO)
        self.assertFalse(out["arch_supported"])
        self.assertEqual(out["files"][0]["blocked_code"], "arch")
        self.assertEqual(out["files"][0]["blocked_reason"],
                         "This worker's llama.cpp does not support nope9000 — update the worker.")

    def test_an_unreadable_header_is_reported_not_fabricated(self):
        self.hub.tree = [tree_file("Broken-Q4_K_M.gguf", 1028, SHA_Q4)]
        self.hub.headers = {"Broken-Q4_K_M.gguf": b"not a gguf at all"}
        out = textcustom.inspect(REPO)
        row = out["files"][0]
        self.assertFalse(row["header_read"])
        self.assertIsNone(row["arch"])
        self.assertIsNone(row["context"])
        self.assertIsNone(row["blocked_code"])
        self.assertIn("could not be read", " ".join(out["warnings"]))

    def test_no_licence_is_reported_not_refused_here(self):
        self.hub.meta = {"sha": SHA40, "cardData": {}, "tags": []}
        self.assertFalse(textcustom.inspect(REPO)["licence"]["named"])
        # 49c: `other` plus a name is a licence
        self.hub.meta = {"sha": SHA40, "cardData": {"license": "other", "license_name": "qwen-research"}}
        licence = textcustom.inspect(REPO)["licence"]
        self.assertEqual((licence["id"], licence["name"], licence["named"]),
                         ("other", "qwen-research", True))
        # ... and the Hub's `license:` tag counts when there is no model card
        self.hub.meta = {"sha": SHA40, "tags": ["license:mit", "gguf"]}
        self.assertEqual(textcustom.inspect(REPO)["licence"]["id"], "mit")
        self.hub.meta = {"sha": SHA40, "cardData": {"license": "unknown"}}
        self.assertFalse(textcustom.inspect(REPO)["licence"]["named"])

    def test_a_dict_licence_or_a_script_url_is_not_taken_at_face_value(self):
        """S3/W10: `cardData.license` may be a dict, and a licence link may be `javascript:`."""
        self.hub.meta = {"sha": SHA40, "cardData": {"license": {"name": "apache-2.0"}}}
        licence = textcustom.inspect(REPO)["licence"]
        self.assertFalse(licence["named"])
        self.assertIsNone(licence["id"])
        self.hub.meta = {"sha": SHA40, "cardData": {"license": "mit",
                                                    "license_link": "javascript:alert(1)"}}
        with self.assertLogs("asr-api.textcustom", level="WARNING"):
            licence = textcustom.inspect(REPO)["licence"]
        self.assertEqual((licence["id"], licence["url"]), ("mit", None))
        self.hub.meta = {"sha": SHA40, "cardData": {"license": "mit",
                                                    "license_link": "https://example.com/mit"}}
        self.assertEqual(textcustom.inspect(REPO)["licence"]["url"], "https://example.com/mit")

    def test_a_malformed_sha_is_refused(self):
        """The Hub's sha is what every entry is pinned to: a bad one would be stored and then dropped."""
        for sha in ("", "main", "7f3c1a2", "z" * 40, 12345):
            self.hub.meta = {"sha": sha, "cardData": {"license": "mit"}}
            with self.assertLogs("asr-api.textcustom", level="WARNING"):
                with self.assertRaises(textcustom.CustomError) as caught:
                    textcustom.inspect(REPO)
            self.assertEqual((caught.exception.status_code, caught.exception.code), (502, "unreachable"),
                             sha)

    def test_caps_come_from_the_environment(self):
        os.environ["TEXT_CUSTOM_TOTAL_MB"] = "1024"
        self.assertEqual(textcustom.inspect(REPO)["disk"]["total_mb"], 1024)

    def test_the_refusals(self):
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.inspect(REPO, source="modelscope")
        self.assertEqual((caught.exception.status_code, caught.exception.code), (400, "source"))

        self.use(FakeHub(meta_status=404))
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.inspect(REPO)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (404, "no_repo"))
        self.assertEqual(caught.exception.message,
                         "Hugging Face has no public unsloth/Qwen3.5-4B-GGUF — it may not exist, be "
                         "private, or need signing in, which this worker doesn't do.")
        for status in (401, 403):
            self.use(FakeHub(meta_status=status))
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.inspect(REPO)
            self.assertEqual(caught.exception.code, "no_repo")

        self.use(FakeHub(error=OSError("connection refused")))
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.inspect(REPO)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (502, "unreachable"))
        self.assertEqual(caught.exception.message,
                         "Hugging Face didn't answer — check this machine's connection.")

        self.use(FakeHub(tree_status=500))
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.inspect(REPO)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (502, "unreachable"))

        self.use(FakeHub(tree=[tree_file("README.md", 10)]))
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.inspect(REPO)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "no_gguf"))
        self.assertEqual(caught.exception.message, "That repository has no GGUF files.")

    def test_only_twelve_files_get_a_header_read(self):
        self.hub.tree = [tree_file(f"M{i}-Q4_K_M.gguf", 1028, hashlib.sha256(bytes([i])).hexdigest())
                         for i in range(15)]
        self.hub.headers = {}
        out = textcustom.inspect(REPO)
        self.assertEqual(len(out["files"]), 15)
        self.assertEqual(len(self.hub.range_calls), 12)
        self.assertFalse(out["files"][-1]["header_read"])
        self.assertIn("Only the first 12 GGUF files were read.", " ".join(out["warnings"]))


# ------------------------------------------------------------------------------------------------ add


class AddTest(StoreCase):
    def body(self, **overrides):
        payload = {"repo": REPO, "file": FILE_Q4, "revision": SHA40, "licence_ack": True}
        payload.update(overrides)
        return payload

    def test_a_new_file_is_stored_pinned_and_not_selected(self):
        self.hub.tree = [tree_file(FILE_Q4, 2_740_937_888, SHA_Q4)]
        added, is_new = textcustom.add(self.body())
        self.assertTrue(is_new)
        self.assertEqual(added["id"], textcustom.make_id(FILE_Q4, SHA_Q4))
        self.assertEqual((added["revision"], added["requested_revision"]), (SHA40, SHA40))
        self.assertEqual((added["repo"], added["repo_url"]), (REPO, f"https://huggingface.co/{REPO}"))
        self.assertEqual((added["file"], added["size_bytes"], added["sha256"]),
                         (FILE_Q4, 2_740_937_888, SHA_Q4))
        self.assertEqual((added["arch"], added["context_length"], added["quant"]),
                         ("qwen35", 262144, "Q4_K_M"))
        self.assertEqual((added["licence"], added["licence_name"]), ("apache-2.0", None))
        self.assertIsNotNone(added["licence_ack_at"])
        self.assertIsNone(added["measured"])
        self.assertEqual([row["id"] for row in textcustom.entries()], [added["id"]])
        # adding never selects it: the card's `model` setting is untouched
        self.assertNotEqual(textmodels.default_id(), added["id"])

    def test_adding_the_same_file_twice_is_idempotent(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        first, is_new = textcustom.add(self.body())
        self.assertTrue(is_new)
        second, again = textcustom.add(self.body())
        self.assertFalse(again)
        self.assertEqual(second, first)
        self.assertEqual(len(textcustom.entries()), 1)

    def test_the_entry_is_written_before_any_download(self):
        """The route starts the download after `add()` returns; a failure then still has a row to retry."""
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        added, _new = textcustom.add(self.body())
        self.assertTrue((Path(self.root) / textcustom.STORE_NAME).exists())
        self.assertEqual(textcustom.entries()[0]["id"], added["id"])

    def test_the_licence_tick_is_required_and_unknown_is_refused(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        for value in (None, False, "true", 1, "yes"):
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.add(self.body(licence_ack=value))
            self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "licence_ack"))
            self.assertEqual(caught.exception.message, "Tick the licence box to add this model.")
        self.assertEqual(textcustom.entries(), [])

        self.hub.meta = {"sha": SHA40, "cardData": {"license": "unknown"}, "tags": []}
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(licence_ack=True))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "no_licence"))
        self.assertEqual(caught.exception.message,
                         "Hugging Face doesn't name a licence for this repository, so the model can't be "
                         "added.")
        self.assertEqual(textcustom.entries(), [])

    def test_a_file_that_left_the_revision_says_so(self):
        self.hub.tree = [tree_file(FILE_BF16, 1028, SHA_BF16)]
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(file=FILE_Q4))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "file_gone"))
        self.assertEqual(caught.exception.message,
                         "That file is not in the repository at this revision any more. Open the repository "
                         "again.")
        for name in ("../etc/passwd", "/abs.gguf", "a/../b.gguf", "not-a-gguf.txt"):
            with self.assertRaises(textcustom.CustomError) as caught:
                textcustom.add(self.body(file=name))
            self.assertEqual(caught.exception.code, "file_gone", name)

    def test_the_caps_each_have_their_own_sentence(self):
        os.environ["TEXT_CUSTOM_MAX_FILE_MB"] = "1024"          # 1 GB, so the sentence names 1 GB
        self.hub.tree = [tree_file(FILE_Q4, 2 * 1024 * 1024 * 1024, SHA_Q4)]
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body())
        self.assertEqual((caught.exception.status_code, caught.exception.code), (409, "cap_file"))
        self.assertEqual(caught.exception.message, "Too big for one file — the limit is 1 GB.")
        self.assertEqual(textcustom.entries(), [])

        os.environ.pop("TEXT_CUSTOM_MAX_FILE_MB")
        os.environ["TEXT_CUSTOM_MAX_MODELS"] = "1"
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        put(entry(file="other.gguf", sha=SHA_BF16))
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body())
        self.assertEqual((caught.exception.status_code, caught.exception.code), (409, "cap_models"))
        self.assertEqual(caught.exception.message, "You can add up to 1 custom model — remove one first.")

        os.environ.pop("TEXT_CUSTOM_MAX_MODELS")
        os.environ["TEXT_CUSTOM_TOTAL_MB"] = "4096"                 # 4 GB, 3 of them already used
        three_gb = 3 * 1024 * 1024 * 1024
        other = entry(file="other.gguf", sha=SHA_BF16, size=three_gb)
        put(other)
        sparse(textmodels.folder(other["id"]) / "other.gguf", three_gb)
        self.hub.tree = [tree_file(FILE_Q4, 2 * 1024 * 1024 * 1024, SHA_Q4)]
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body())
        self.assertEqual((caught.exception.status_code, caught.exception.code), (409, "cap_bytes"))
        self.assertEqual(caught.exception.message,
                         "Custom models are using 3 GB of 4 GB — remove one to add another.")

    def test_the_caps_are_rechecked_under_the_lock(self):
        """W2: two adds at the same moment cannot both pass a 1-model cap."""
        os.environ["TEXT_CUSTOM_MAX_MODELS"] = "1"
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4), tree_file("Other-Q4_K_M.gguf", 1028, SHA_BF16)]
        barrier = threading.Barrier(2)
        results = []

        def run(name):
            barrier.wait()
            try:
                textcustom.add(self.body(file=name))
                results.append("ok")
            except textcustom.CustomError as exc:
                results.append(exc.code)

        threads = [threading.Thread(target=run, args=(name,))
                   for name in (FILE_Q4, "Other-Q4_K_M.gguf")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(results), ["cap_models", "ok"])
        self.assertEqual(len(textcustom.entries()), 1)

    def test_concurrent_adds_of_the_same_file_leave_one_entry(self):
        """W2: the read → mutate → write is one locked step, so no add can lose another's entry."""
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        barrier = threading.Barrier(6)
        results = []

        def run():
            barrier.wait()
            try:
                results.append(textcustom.add(self.body())[1])
            except textcustom.CustomError as exc:      # pragma: no cover - the failure is the assertion
                results.append(exc.code)

        threads = [threading.Thread(target=run) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(results.count(True), 1, results)
        self.assertEqual(results.count(False), 5, results)
        self.assertEqual(len(textcustom.entries()), 1)

    def test_a_split_file_cannot_be_added(self):
        self.hub.tree = [tree_file("Model-00001-of-00002.gguf", 10, SHA_Q4),
                         tree_file("Model-00002-of-00002.gguf", 20, SHA_BF16)]
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(file="Model-00001-of-00002.gguf"))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "split"))

    def test_a_vision_projector_cannot_be_added(self):
        self.hub.tree = [tree_file("mmproj-F16.gguf", 1028, SHA_BF16)]
        self.hub.headers = {"mmproj-F16.gguf": header_bytes(arch="clip", context=None)}
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(file="mmproj-F16.gguf"))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "not_model"))
        self.assertEqual(caught.exception.message,
                         "That file is a vision projector, not a text model — pick the model's own GGUF.")
        self.assertEqual(textcustom.entries(), [])

    def test_a_projector_is_refused_by_type_too(self):
        self.hub.tree = [tree_file("encoder-F16.gguf", 1028, SHA_BF16)]
        self.hub.headers = {"encoder-F16.gguf": gguf(kv_string("general.architecture", "clip"),
                                                     kv_string("general.type", "mmproj"))}
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(file="encoder-F16.gguf"))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "not_model"))

    def test_an_ordinary_model_header_stays_addable(self):
        """The gate must not catch a real model: `general.type: model` is addable."""
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        self.hub.headers = {FILE_Q4: gguf(kv_string("general.architecture", "qwen35"),
                                          kv_string("general.type", "model"),
                                          kv_uint32("qwen35.context_length", 262144))}
        added, is_new = textcustom.add(self.body())
        self.assertTrue(is_new)
        self.assertEqual((added["arch"], added["context_length"]), ("qwen35", 262144))

    def test_a_file_without_a_checksum_cannot_be_added(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028)]                 # no LFS oid: a git sha1, not a sha256
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body())
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "no_sha"))
        self.assertEqual(caught.exception.message,
                         "Hugging Face doesn't publish a checksum for this file, so it can't be verified.")
        self.assertEqual(textcustom.entries(), [])

    def test_an_unsupported_architecture_is_refused_before_downloading(self):
        self.hub.tree = [tree_file("Mystery-Q4_K_M.gguf", 1028, SHA_Q4)]
        self.hub.headers = {"Mystery-Q4_K_M.gguf": header_bytes(arch="nope9000")}
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.add(self.body(file="Mystery-Q4_K_M.gguf"))
        self.assertEqual((caught.exception.status_code, caught.exception.code), (422, "arch"))
        self.assertEqual(caught.exception.message,
                         "This worker's llama.cpp does not support nope9000 — update the worker.")
        self.assertEqual(textcustom.entries(), [])

    def test_the_client_is_never_trusted_for_size_sha_or_arch(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        self.hub.headers = {FILE_Q4: HEADER_Q4}
        added, _new = textcustom.add(self.body(size_bytes=1, sha256="0" * 64, arch="llama"))
        self.assertEqual((added["size_bytes"], added["sha256"], added["arch"]),
                         (1028, SHA_Q4, "qwen35"))


# ------------------------------------------------------------------------------------------------ remove


class RemoveTest(StoreCase):
    def test_an_entry_with_nothing_on_disk_is_removed(self):
        row = entry()
        put(row, entry(file="keep.gguf", sha=SHA_BF16))
        out = textcustom.remove_from_list(row["id"])
        self.assertEqual(out, {"ok": True, "removed": row["id"]})
        self.assertEqual([r["id"] for r in textcustom.entries()],
                         [textcustom.make_id("keep.gguf", SHA_BF16)])
        self.assertNotIn(row["id"], textmodels.registry())

    def test_the_three_guards_say_why(self):
        row = entry()
        put(row)
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.remove_from_list(row["id"], loaded=True)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (409, "loaded"))
        self.assertEqual(caught.exception.message, "In memory — unload it to remove it.")
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.remove_from_list(row["id"], downloading=True)
        self.assertEqual(caught.exception.code, "downloading")
        self.assertEqual(caught.exception.message, "Wait for the download to finish.")
        sparse(textmodels.path(row["id"]), 1028)
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.remove_from_list(row["id"])
        self.assertEqual(caught.exception.code, "on_disk")
        self.assertEqual(caught.exception.message, "Remove it from disk first.")
        self.assertEqual(len(textcustom.entries()), 1)                 # nothing was dropped
        # the file really is what blocks it: removing the folder allows the removal
        shutil.rmtree(textmodels.folder(row["id"]))
        self.assertEqual(textcustom.remove_from_list(row["id"])["removed"], row["id"])

    def test_an_unknown_or_builtin_id_is_400(self):
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.remove_from_list("nope")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("unknown text model: 'nope'; this worker offers", caught.exception.message)
        with self.assertRaises(textcustom.CustomError) as caught:
            textcustom.remove_from_list("text-qwen3.5-2b-q4")
        self.assertEqual((caught.exception.status_code, caught.exception.code), (400, "not_custom"))


# ------------------------------------------------------------------------------------------------ downloader


class DownloaderCustomTest(StoreCase):
    DATA = b"GGUF" + bytes(range(256)) * 4

    def setUp(self):
        super().setUp()
        self.data = self.DATA
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.row = entry(size=len(self.data), sha=self.sha, id="custom-test-abcd1234")
        put(self.row)
        self.transport = FakeTransport({FILE_Q4: self.data})
        self.downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 4096)
        patcher = patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_url_uses_the_pinned_revision(self):
        self.downloader.start(self.row["id"])
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"),
                        self.downloader.snapshot())
        self.assertEqual(self.transport.opened,
                         [f"https://huggingface.co/{REPO}/resolve/{SHA40}/{FILE_Q4}"])
        self.assertTrue(textmodels.installed(self.row["id"]))
        self.assertTrue(textmodels.checksum_checked(self.row["id"]))

    def test_a_builtin_row_still_reads_main(self):
        """#49 must not change a built-in row's URL: it has no revision, so it is `main`."""
        put()
        name = "Qwen3.5-2B-Q4_K_M.gguf"
        data = b"builtin"
        transport = FakeTransport({name: data})
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 8188)
        downloader._fetch("text-qwen3.5-2b-q4", name, len(data), hashlib.sha256(data).hexdigest())
        self.assertEqual(transport.opened,
                         ["https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/"
                          "Qwen3.5-2B-Q4_K_M.gguf"])
        self.assertEqual((textmodels.folder("text-qwen3.5-2b-q4") / name).read_bytes(), data)

    def test_a_file_name_with_a_space_is_quoted(self):
        name = "my model Q4_K_M.gguf"
        row = entry(id="custom-my-model-abcd1234", file=name, size=len(self.data), sha=self.sha)
        put(row)
        transport = FakeTransport({name: self.data})
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 4096)
        downloader.start(row["id"])
        self.assertTrue(wait_for(lambda: downloader.snapshot()["status"] == "done"))
        self.assertEqual(transport.opened,
                         [f"https://huggingface.co/{REPO}/resolve/{SHA40}/my%20model%20Q4_K_M.gguf"])

    def test_a_custom_download_is_never_gated_by_the_card(self):
        """Q5: on an `off` card (4 GB here) the file still downloads; it just cannot run."""
        downloader = textdownloader.TextDownloader(self.transport, card_total=lambda: 4096)
        downloader.start(self.row["id"])
        self.assertTrue(wait_for(lambda: downloader.snapshot()["status"] == "done"))
        # ... while a built-in row below its own floor is still refused in the card's words
        with self.assertRaises(textdownloader.TextDownloadRefused):
            downloader.start("text-qwen3.5-9b-q4")

    def test_a_row_this_worker_refused_is_not_offered_again(self):
        """W4: `Retry download` on a refused model answers 409 with the row's sentence, not a new download."""
        put(entry(id="custom-test-abcd1234", size=len(self.data), sha=self.sha,
                  load_refused={"at": "2026-10-28T09:00:00Z", "reason": "bad magic",
                                "arch": "qwen35", "arch_supported": True}))
        with self.assertRaises(textdownloader.TextDownloadRefused) as caught:
            self.downloader.start("custom-test-abcd1234")
        self.assertEqual(str(caught.exception),
                         "This worker's llama.cpp could not load Qwen3.5-4B-Q4_K_M.gguf — try another "
                         "quant, or update the worker.")
        self.assertEqual(self.transport.opened, [])

    def test_a_refusal_from_an_older_table_does_not_block_a_retry(self):
        """W4: the refusal recorded by a worker that lacked the arch is stale once this one supports it."""
        put(entry(id="custom-test-abcd1234", size=len(self.data), sha=self.sha,
                  load_refused={"at": "2026-10-28T09:00:00Z", "reason": "unknown architecture",
                                "arch": "qwen35", "arch_supported": False}))
        self.assertIsNone(textmodels.get("custom-test-abcd1234").blocked_reason)
        self.downloader.start("custom-test-abcd1234")
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        self.assertNotIn("load_refused", textcustom.entries()[0])

    def test_a_vanished_entry_never_wedges_the_downloader(self):
        """A row removed between `start()` and the thread's first statement must fail the run, not hang it."""
        row = entry(size=len(self.data), sha=self.sha)
        put(row)
        real_get = textmodels.get

        def flaky(model_id):
            if threading.current_thread().name == "text-download":
                raise textmodels.UnknownTextModel(f"unknown text model: {model_id!r}")
            return real_get(model_id)

        with patch.object(textdownloader.textmodels, "get", flaky):
            self.downloader.start(row["id"])
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"),
                            self.downloader.snapshot())
        state = self.downloader.snapshot()
        self.assertEqual(state["status"], "failed")
        self.assertIn("unknown text model", state["error"])
        self.assertIsNone(self.downloader._thread)                 # the finally cleared the handle
        self.assertFalse(self.downloader._cancel_requested)
        # ... and the next download starts normally instead of answering "already running"/"still stopping"
        self.downloader.start(row["id"])
        self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))

    def test_a_write_failure_is_named_in_the_cards_words(self):
        real_open = open

        def fake_open(path, *args, **kwargs):
            if str(path).endswith(".part"):
                raise OSError(28, "No space left on device")
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", fake_open):
            self.downloader.start(self.row["id"])
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"))
        state = self.downloader.snapshot()
        self.assertEqual(state["error"],
                         "Couldn't write the file — [Errno 28] No space left on device.")
        self.assertFalse(textmodels.folder(self.row["id"]).joinpath(FILE_Q4).exists())

    def test_a_file_the_worker_cannot_load_is_removed_and_reported(self):
        with patch.object(textcustom, "probe_load",
                          lambda *a, **k: ("refused", "unknown model architecture: 'qwen35'")):
            self.downloader.start(self.row["id"])
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "failed"),
                            self.downloader.snapshot())
        state = self.downloader.snapshot()
        self.assertEqual(state["error"],
                         "This worker's llama.cpp could not load Qwen3.5-4B-Q4_K_M.gguf — try another "
                         "quant, or update the worker.")
        self.assertFalse(textmodels.folder(self.row["id"]).exists())
        self.assertFalse(textmodels.installed(self.row["id"]))
        stored = textcustom.entries()
        self.assertEqual(len(stored), 1)        # the entry stays, to see the reason or remove it
        self.assertIn("load_refused", stored[0])

    def test_a_timeout_never_deletes_a_verified_download(self):
        """C2: a probe with no answer leaves the file and the row exactly as they are."""
        with patch.object(textcustom, "probe_load",
                          lambda *a, **k: ("unavailable", "the load probe did not answer within 30 s")):
            self.downloader.start(self.row["id"])
            self.assertTrue(wait_for(lambda: self.downloader.snapshot()["status"] == "done"))
        self.assertTrue(textmodels.installed(self.row["id"]))
        self.assertNotIn("load_refused", textcustom.entries()[0])
        self.assertIsNone(textmodels.get(self.row["id"]).blocked_reason)

    def test_the_guarded_state_really_holds_the_lock(self):
        """W2: while the delete route holds it, `start()` must block (not slip in and write a dead folder)."""
        put()
        row = entry(id="custom-second-abcd1234", size=len(self.data), sha=self.sha)
        put(row)
        transport = FakeTransport({FILE_Q4: self.data})
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 4096)
        entered, leaving = threading.Event(), threading.Event()

        def start_second():
            entered.set()
            leaving.wait(10)
            downloader.start(row["id"])

        with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
            thread = threading.Thread(target=start_second, daemon=True)
            with downloader.guarded_state() as state:
                self.assertEqual(state["status"], "idle")
                thread.start()
                self.assertTrue(entered.wait(5))
                leaving.set()                       # the starter now tries to take the lock
                time.sleep(0.3)                     # and must be stuck on it
                self.assertTrue(thread.is_alive(), "start() did not block on the guarded state")
            thread.join(10)
            self.assertFalse(thread.is_alive())
            self.assertTrue(wait_for(lambda: downloader.snapshot()["status"] == "done"),
                            downloader.snapshot())


# ------------------------------------------------------------------------------------------------ /health


class HealthCustomTest(StoreCase):
    GPU = {"gpu": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_used_mb": 400,
           "vram_total_mb": 8188, "vram_free_mb": 7788, "util_pct": 3, "temp_c": 48}

    def setUp(self):
        super().setUp()
        self.row = entry(size=1028, id="custom-qwen3.5-4b-q4_k_m-abcdef12")
        put(self.row)
        sparse(textmodels.folder(self.row["id"]) / FILE_Q4, 1028)
        for patcher in (patch.object(server, "_sys", lambda: dict(self.GPU)),
                        patch.object(models, "MODELS_ROOT", self.root),
                        patch.object(server.TEXT_RUNTIME, "_probe",
                                     return_value={"installed": True, "version": "0.3.36",
                                                   "gpu_offload": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        server.TEXT_RUNTIME.capabilities(refresh=True)
        self.addCleanup(setattr, server.TEXT_RUNTIME, "_caps", None)
        last_card = dict(server._last_card)
        server._last_card.update(total_mb=None, gpu_name=None)
        self.addCleanup(server._last_card.update, last_card)

    def test_the_custom_block_and_rows(self):
        block = server.health()["text_model"]
        self.assertEqual(set(block["custom"]), {"supported", "used_mb", "total_mb", "models", "max_models",
                                                "max_file_mb", "free_disk_mb",
                                                "supported_architectures"})
        self.assertEqual((block["custom"]["models"], block["custom"]["max_models"]), (1, 5))
        self.assertEqual(block["custom"]["used_mb"], 1)
        self.assertEqual(block["custom"]["total_mb"], 24 * 1024)
        self.assertTrue(block["custom"]["supported"])

        rows = block["models"]
        self.assertEqual(len(rows), 6)
        self.assertEqual([row["id"] for row in rows[:5]], list(textmodels.MODELS))
        custom = rows[-1]
        self.assertEqual(custom["id"], self.row["id"])
        self.assertTrue(custom["custom"])
        self.assertEqual(custom["group"], "custom")
        self.assertEqual(custom["revision"], SHA40)
        self.assertEqual((custom["arch"], custom["context_length"]), ("qwen35", 262144))
        self.assertEqual(custom["licence"], "apache-2.0")
        self.assertIsNone(custom["licence_name"])
        self.assertTrue(custom["vram_unknown"] and custom["vram_estimated"])
        for key in ("peak_mb", "need_mb", "kv_mb", "kv_mb_per_1k"):
            self.assertIsNone(custom[key], key)              # never an invented peak
        self.assertIsNone(custom["blocked_reason"])
        self.assertTrue(custom["installed"])
        self.assertFalse(custom["checksum_checked"])           # no marker in this test
        self.assertEqual(custom["label"], "Qwen3.5-4B-Q4_K_M")
        self.assertEqual(custom["download"]["status"], "idle")
        self.assertEqual(custom["min_total_mb"], 1)            # W3: the file's own size, a lower bound
        self.assertTrue(custom["allowed"])

    def test_a_builtin_row_is_unchanged_and_still_the_only_suggested_one(self):
        block = server.health()["text_model"]
        rows = block["models"]
        suggested = [row["key"] for row in rows if row["suggested"]]
        self.assertEqual(suggested, ["3.5-2b"])
        self.assertTrue(rows[0]["suggested"])
        self.assertFalse(any(row["suggested"] for row in rows if row["custom"]))
        builtin = next(row for row in rows if row["key"] == "3.5-2b")
        self.assertFalse(builtin["custom"])
        self.assertIsNone(builtin["group"])
        self.assertIsNone(builtin["revision"])
        self.assertFalse(builtin["vram_unknown"])
        self.assertEqual(builtin["kv_mb_per_1k"], 14)
        self.assertEqual(builtin["peak_mb"], 1674)

    def test_a_custom_row_that_cannot_be_loaded_says_why(self):
        put(entry(id="custom-x-abcdef12", arch="nope9000"))
        row = server.health()["text_model"]["models"][-1]
        self.assertEqual(row["blocked_reason"],
                         "This worker's llama.cpp does not support nope9000 — update the worker.")
        self.assertFalse(row["allowed"])                 # not a usable model, whatever the VRAM says


# ------------------------------------------------------------------------------------------------ routes


class RouteTest(StoreCase):
    def call(self, fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body)
        return 200, res

    def test_inspect_and_its_refusals(self):
        status, body = self.call(server.text_custom_inspect, {"repo": REPO})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["repo"], REPO)
        self.assertEqual(len(body["files"]), 2)

        status, body = self.call(server.text_custom_inspect, {"repo": "https://x.example/o/n"})
        self.assertEqual((status, body["code"]), (422, "host"))
        status, body = self.call(server.text_custom_inspect, {"repo": ""})
        self.assertEqual((status, body["code"]), (422, "bad_repo"))
        self.use(FakeHub(meta_status=404))
        status, body = self.call(server.text_custom_inspect, {"repo": REPO})
        self.assertEqual((status, body["code"]), (404, "no_repo"))
        self.assertEqual(body["error"],
                         "Hugging Face has no public unsloth/Qwen3.5-4B-GGUF — it may not exist, be "
                         "private, or need signing in, which this worker doesn't do.")
        status, body = self.call(server.text_custom_inspect, ["not a dict"])
        self.assertEqual(status, 400)

    def test_add_starts_the_download_and_reports_it(self):
        self.hub.tree = [tree_file(FILE_Q4, len(DATA_Q4), SHA_Q4)]
        transport = FakeTransport({FILE_Q4: DATA_Q4})
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", downloader):
            with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
                status, body = self.call(server.text_custom_add,
                                         {"repo": REPO, "file": FILE_Q4, "revision": SHA40,
                                          "licence_ack": True})
                self.assertEqual(status, 202, body)
                self.assertTrue(body["added"])
                self.assertEqual(body["model_id"], textcustom.make_id(FILE_Q4, SHA_Q4))
                self.assertEqual(body["download"]["status"], "running")
                self.assertIn(body["model_id"], [row["id"] for row in body["text_model"]["models"]])
                self.assertTrue(wait_for(lambda: downloader.snapshot()["status"] == "done"))
                # a second add of the same file is a 200: the entry exists and the file is there
                status, body = self.call(server.text_custom_add,
                                         {"repo": REPO, "file": FILE_Q4, "revision": SHA40,
                                          "licence_ack": True})
        self.assertEqual(status, 200, body)
        self.assertFalse(body["added"])
        self.assertEqual(body["download"]["status"], "done")

    def test_add_while_another_download_runs_is_200_with_the_waiting_warning(self):
        self.hub.tree = [tree_file(FILE_Q4, len(DATA_Q4), SHA_Q4)]
        transport = FakeTransport({FILE_Q4: DATA_Q4}, chunk=4, delay=0.05)
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", downloader):
            with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
                with patch.object(downloader, "_run"):        # hold the state at "running"
                    status, body = self.call(server.text_custom_add,
                                             {"repo": REPO, "file": FILE_Q4, "licence_ack": True})
                    self.assertEqual(status, 202, body)
                    status, body = self.call(server.text_custom_add,
                                             {"repo": REPO, "file": FILE_Q4, "licence_ack": True})
                    self.assertEqual(status, 200, body)
                    self.assertFalse(body["added"])
                    self.assertEqual(body["warning"], "Wait for the download to finish.")
                    self.assertEqual(body["download"], {"status": "running"})
                    downloader.cancel()

    def test_add_refusals_are_the_approved_sentences(self):
        self.hub.tree = [tree_file(FILE_Q4, 1028, SHA_Q4)]
        status, body = self.call(server.text_custom_add, {"repo": REPO, "file": FILE_Q4})
        self.assertEqual((status, body["code"]), (422, "licence_ack"))
        self.assertEqual(body["error"], "Tick the licence box to add this model.")
        self.hub.meta = {"sha": SHA40, "cardData": {}, "tags": []}
        status, body = self.call(server.text_custom_add,
                                 {"repo": REPO, "file": FILE_Q4, "licence_ack": True})
        self.assertEqual((status, body["code"]), (422, "no_licence"))
        status, body = self.call(server.text_custom_add,
                                 {"repo": REPO, "file": "gone.gguf", "licence_ack": True})
        self.assertEqual((status, body["code"]), (422, "file_gone"))
        status, body = self.call(server.text_custom_add, None)
        self.assertEqual(status, 400)

    def test_delete_drops_the_entry(self):
        row = entry()
        put(row)
        status, body = self.call(server.text_custom_delete, row["id"], None)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["ok"], body["removed"]), (True, row["id"]))
        self.assertEqual(textcustom.entries(), [])
        self.assertEqual(body["text_model"]["custom"]["models"], 0)

    def test_delete_guards(self):
        row = entry()
        put(row)
        sparse(textmodels.path(row["id"]), 1028)
        status, body = self.call(server.text_custom_delete, row["id"], None)
        self.assertEqual((status, body["error"]), (409, "Remove it from disk first."))
        self.assertEqual(len(textcustom.entries()), 1)
        os.unlink(textmodels.path(row["id"]))
        with patch.object(server.TEXT_RUNTIME, "stats",
                          lambda: {"model": row["id"], "loaded": True, "idle_unload_min": 5,
                                   "evicted_whisper": False, "last_used_at": None, "error": None}):
            status, body = self.call(server.text_custom_delete, row["id"], None)
        self.assertEqual((status, body["error"]), (409, "In memory — unload it to remove it."))
        status, body = self.call(server.text_custom_delete, "nope", None)
        self.assertEqual(status, 400)
        self.assertIn("this worker offers", body["error"])
        status, body = self.call(server.text_custom_delete, "text-qwen3.5-2b-q4", None)
        self.assertEqual((status, body["code"]), (400, "not_custom"))
        status, body = self.call(server.text_custom_delete, "", None)
        self.assertEqual(status, 400)

    def test_delete_is_refused_while_a_download_runs(self):
        row = entry(size=len(DATA_Q4), sha=SHA_Q4)
        put(row)
        transport = FakeTransport({FILE_Q4: DATA_Q4}, chunk=4, delay=0.05)
        downloader = textdownloader.TextDownloader(transport, card_total=lambda: 8188)
        with patch.object(server, "TEXT_DOWNLOAD", downloader):
            with patch.object(textcustom, "probe_load", lambda *a, **k: ("ok", "ok")):
                downloader.start(row["id"])
                self.assertTrue(wait_for(lambda: downloader.snapshot()["status"] == "running"))
                try:
                    status, body = self.call(server.text_custom_delete, row["id"], None)
                finally:
                    downloader.cancel()
        self.assertEqual((status, body["error"]), (409, "Wait for the download to finish."))
        self.assertEqual(len(textcustom.entries()), 1)

    def test_a_custom_model_is_requestable_like_a_builtin(self):
        """Every route that looks a model up reads `registry()`, so a `custom-…` id really works."""
        row = entry()
        put(row)
        sparse(textmodels.path(row["id"]), 1028)
        self.assertEqual(server._text_model_arg({"model": row["id"]}), row["id"])
        self.assertEqual(server._context_model(row["id"]), row["id"])

    def test_a_context_change_for_a_custom_row_is_409_not_a_fabricated_507(self):
        """W3: no peak is known, so the answer is "can't be checked" and the context is left alone."""
        row = entry(size=2_000 * 1024 * 1024)
        put(row)
        before = server.TEXT_RUNTIME.n_ctx
        with patch.object(server, "_sys", lambda: {"gpu": "fake", "vram_total_mb": 8188,
                                                   "vram_free_mb": 300, "vram_used_mb": 7888,
                                                   "util_pct": 3, "temp_c": 48}):
            status, body = self.call(server.text_context, {"n_ctx": 32768, "model": row["id"]})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["error"], textcustom.CONTEXT_UNKNOWN)
        self.assertEqual(body["error"],
                         "This model's memory use isn't known, so the context can't be checked against "
                         "this card.")
        # W4 (app review): the code is what tells the app this is *not* a busy worker, so it keeps the
        # owner's context preference instead of dropping it as a failed save.
        self.assertEqual(body["code"], "context_unknown")
        self.assertNotIn("busy", body)
        self.assertTrue(body["vram_unknown"])
        self.assertIsNone(body["peak_mb"])
        self.assertEqual(server.TEXT_RUNTIME.n_ctx, before)
        # nothing was applied: the active context is still the one this worker was using
        self.assertEqual(server.TEXT_RUNTIME.n_ctx, textmodels.DEFAULT_N_CTX)
        self.assertEqual(server.text_context({"n_ctx": before})["n_ctx"], before)

    def test_a_busy_worker_409_carries_no_context_code(self):
        """The other 409 must stay distinguishable: `busy: true`, no `code`, and the context kept."""
        row = entry()
        put(row)
        before = server.TEXT_RUNTIME.n_ctx
        with patch.object(server, "TEXT_WAIT_S", 0.05):
            server._model_lock.acquire()
            try:
                status, body = self.call(server.text_context, {"n_ctx": 32768, "model": row["id"]})
            finally:
                server._model_lock.release()
        self.assertEqual(status, 409, body)
        self.assertIs(body["busy"], True)
        self.assertNotIn("code", body)
        self.assertNotIn("context_unknown", json.dumps(body))
        self.assertEqual(server.TEXT_RUNTIME.n_ctx, before)

    def test_generate_refuses_a_row_this_worker_cannot_load(self):
        """S6: a blocked row is answered with its own sentence, never pushed into the loader."""
        row = entry(arch="nope9000")
        put(row)
        status, body = self.call(server.text_generate, {"user": "hello", "model": row["id"]})
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"],
                         "This worker's llama.cpp does not support nope9000 — update the worker.")

    def test_an_entry_the_probe_refused_is_refused_the_same_way(self):
        row = entry(load_refused={"at": "2026-10-28T09:00:00Z", "reason": "bad magic",
                                  "arch": "qwen35", "arch_supported": True})
        put(row)
        status, body = self.call(server.text_generate, {"user": "hello", "model": row["id"]})
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"],
                         "This worker's llama.cpp could not load Qwen3.5-4B-Q4_K_M.gguf — try another "
                         "quant, or update the worker.")


# ------------------------------------------------------------------------------------------------ the transport


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b""):
        self.status_code = status
        self.headers = dict(headers or {})
        self.body = body
        self.closed = False

    def iter_content(self, size):
        for index in range(0, len(self.body), size):
            yield self.body[index:index + size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []
        self.trust_env = True
        self.closed = False

    def get(self, url, headers=None, stream=False, timeout=None, allow_redirects=None):
        self.requests.append({"url": url, "headers": dict(headers or {}), "stream": stream,
                              "allow_redirects": allow_redirects})
        if not self.answers:
            raise AssertionError(f"unexpected request for {url}")
        return self.answers.pop(0)

    def close(self):
        self.closed = True


@contextlib.contextmanager
def fake_requests(*answers):
    sessions = []

    def factory():
        session = FakeSession(answers)
        sessions.append(session)
        return session

    with patch("requests.Session", side_effect=factory):
        yield sessions


class TransportTest(unittest.TestCase):
    """W1/W8: the two calls `Http` makes, tested at the requests seam (no network)."""

    URL = "https://huggingface.co/api/models/owner/name/revision/main"
    RANGE_URL = "https://huggingface.co/owner/name/resolve/" + SHA40 + "/x.gguf"

    def http(self, **kwargs):
        return textcustom.Http(timeout=(1, 2), range_timeout=(1, 2), **kwargs)

    def test_a_redirect_to_another_host_is_never_fetched(self):
        with fake_requests(FakeResponse(302, {"Location": "https://evil.example/x"})) as sessions:
            with self.assertRaises(OSError):
                self.http().get_json(self.URL)
        self.assertEqual(len(sessions[0].requests), 1)                 # the evil hop was not requested
        self.assertEqual(sessions[0].requests[0]["url"], self.URL)

    def test_a_redirect_inside_huggingface_is_followed(self):
        answer = {"sha": SHA40, "cardData": {"license": "mit"}}
        with fake_requests(FakeResponse(302, {"Location": "/api/models/owner/name/revision/" + SHA40}),
                           FakeResponse(200, body=json.dumps(answer).encode())) as sessions:
            status, payload = self.http().get_json(self.URL)
        self.assertEqual(status, 200)
        self.assertEqual(payload["sha"], SHA40)
        self.assertEqual([r["url"] for r in sessions[0].requests],
                         [self.URL, f"https://huggingface.co/api/models/owner/name/revision/{SHA40}"])

    def test_a_redirect_to_the_cdn_is_followed(self):
        with fake_requests(FakeResponse(307, {"Location": "https://cdn-lfs.huggingface.co/x"}),
                           FakeResponse(200, body=b"{}")) as sessions:
            self.assertEqual(self.http().get_json(self.URL), (200, {}))
        self.assertEqual(len(sessions[0].requests), 2)

    def test_a_redirect_loop_is_bounded(self):
        answers = [FakeResponse(302, {"Location": "/loop"})] * 7
        with fake_requests(*answers):
            with self.assertRaises(OSError):
                self.http().get_json(self.URL)

    def test_the_session_ignores_the_environment(self):
        with fake_requests(FakeResponse(200, body=b"{}")) as sessions:
            self.http().get_json(self.URL)
        session = sessions[0]
        self.assertFalse(session.trust_env)                              # no proxy / .netrc
        self.assertIs(session.requests[0]["allow_redirects"], False)     # hops are ours to check
        self.assertEqual(session.requests[0]["headers"]["Accept-Encoding"], "identity")
        self.assertTrue(session.closed)

    def test_a_json_body_over_the_cap_is_refused(self):
        with fake_requests(FakeResponse(200, body=b"{" + b" " * 64 + b"}")):
            with self.assertRaises(OSError):
                self.http(max_json=16).get_json(self.URL)

    def test_a_ranged_read_needs_a_206(self):
        with fake_requests(FakeResponse(200, body=b"GGUF" * 4)):
            with self.assertRaises(OSError):
                self.http().get_range(self.RANGE_URL, 0, 8)

    def test_a_ranged_read_needs_a_content_range_at_the_offset(self):
        with fake_requests(FakeResponse(206, {"Content-Range": "bytes 10-19/100"}, body=b"0123456789")):
            with self.assertRaises(OSError):
                self.http().get_range(self.RANGE_URL, 0, 10)
        with fake_requests(FakeResponse(206, {})):
            with self.assertRaises(OSError):
                self.http().get_range(self.RANGE_URL, 0, 10)

    def test_a_compressed_partial_answer_is_refused(self):
        with fake_requests(FakeResponse(206, {"Content-Range": "bytes 0-9/100",
                                              "Content-Encoding": "gzip"}, body=b"0123456789")):
            with self.assertRaises(OSError):
                self.http().get_range(self.RANGE_URL, 0, 10)

    def test_a_good_partial_answer_is_exact_and_bounded(self):
        with fake_requests(FakeResponse(206, {"Content-Range": "bytes 0-3/10"},
                                        body=b"GGUF" + b"x" * 20)) as sessions:
            data = self.http().get_range(self.RANGE_URL, 0, 4)
        self.assertEqual(data, b"GGUF")
        self.assertEqual(sessions[0].requests[0]["headers"]["Range"], "bytes=0-3")
        self.assertEqual(sessions[0].requests[0]["headers"]["Accept-Encoding"], "identity")

    def test_a_redirect_in_a_ranged_read_is_checked_too(self):
        with fake_requests(FakeResponse(302, {"Location": "https://evil.example/f.gguf"})) as sessions:
            with self.assertRaises(OSError):
                self.http().get_range(self.RANGE_URL, 0, 8)
        self.assertEqual(len(sessions[0].requests), 1)

    def test_the_unreachable_sentence_covers_a_bad_redirect(self):
        with fake_requests(FakeResponse(302, {"Location": "https://evil.example/x"})):
            with patch.object(textcustom, "HTTP", textcustom.Http()):
                with self.assertRaises(textcustom.CustomError) as caught:
                    textcustom.hf_meta("owner/name", "main")
        self.assertEqual((caught.exception.status_code, caught.exception.code), (502, "unreachable"))
        self.assertEqual(caught.exception.message,
                         "Hugging Face didn't answer — check this machine's connection.")


if __name__ == "__main__":
    unittest.main()
