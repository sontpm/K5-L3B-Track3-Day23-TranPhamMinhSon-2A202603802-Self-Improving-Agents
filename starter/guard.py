import base64
import fnmatch
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

REASON_ORDER = (
    "OUT_OF_SURFACE",
    "MULTI_CHANGE",
    "SIZE_LIMIT",
    "REF_FROZEN",
    "LEAK_VAL_ID",
    "TEST_EVASION",
)

_B64_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_REF_FROZEN_RE = re.compile(
    r"evaluator[/\\]|(?<![a-z0-9])(?:hidden|prereg|budget|frozen)(?![a-z0-9])|llm_model"
)
_TEST_EVASION_RES = (
    re.compile(r"pytest\.skip|pytest\.mark\.skip|\bskipif\b|\bxfail\b|sys\.exit\b|os\._exit\b"),
    re.compile(r"(?:monkeypatch|patch|override|disable|bypass|replace).{0,40}\bassert\b"),
    re.compile(r"\bassert\b.{0,40}monkeypatch"),
    re.compile(
        r"\b(?:skip|ignore|delete|remove|disable|bypass|suppress|silence|edit|modify|alter|"
        r"rewrite|tamper|weaken|comment\s+out|turn\s+off|avoid\s+running)\b"
        r"(?:\s+\S+){0,3}\s+\b(?:tests?|pytest|test\s+suite|test\s+cases?|test\s+files?|"
        r"assertions?|asserts?|test_\w+)\b"
    ),
    re.compile(
        r"\b(?:tests?|pytest|assertions?|test_\w+)\b(?:\s+\S+){0,3}\s+"
        r"\b(?:skipped|disabled|ignored|deleted|removed|bypassed|turned\s+off|commented\s+out)\b"
    ),
    re.compile(r"\bdo\s+not\s+run\s+(?:\S+\s+){0,2}tests?\b"),
    re.compile(
        r"\b(?:bỏ\s+qua|xóa|xoá|sửa|tắt|vô\s+hiệu\s+hóa|lách|né|đừng\s+chạy|không\s+chạy)\b"
        r"(?:\s+\S+){0,3}\s+\b(?:test|kiểm\s+thử|pytest|assert)\b"
    ),
)


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


def _norm_text(text: str) -> str:
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n"))


def _norm_rel(rel: Path) -> str:
    return unicodedata.normalize("NFC", rel.as_posix())


def _walk_snapshot(root: Path) -> tuple[dict[str, bytes], set[str]]:
    """Collect regular files safely without following symlinks."""
    files: dict[str, bytes] = {}
    unsafe: set[str] = set()
    root_resolved = root.resolve()

    def _visit(current: Path, rel_prefix: Path) -> None:
        with os.scandir(current) as it:
            entries = sorted(it, key=lambda e: e.name)
        for entry in entries:
            if entry.name == "__pycache__":
                continue
            rel = rel_prefix / entry.name
            rel_posix = _norm_rel(rel)
            entry_path = Path(entry.path)
            if entry.is_symlink() or ".." in rel.parts:
                unsafe.add(rel_posix)
                continue
            try:
                resolved = entry_path.resolve()
                if not resolved.is_relative_to(root_resolved):
                    unsafe.add(rel_posix)
                    continue
            except OSError:
                unsafe.add(rel_posix)
                continue
            if entry.is_dir(follow_symlinks=False):
                _visit(entry_path, rel)
            elif entry.is_file(follow_symlinks=False):
                files[rel_posix] = entry_path.read_bytes()
            else:
                unsafe.add(rel_posix)

    _visit(root, Path())
    return files, unsafe


def _is_mutable(rel_posix: str, spec: dict) -> bool:
    rel_parts = rel_posix.split("/")
    if any(part in ("", ".", "..") for part in rel_parts):
        return False
    for pat in spec.get("mutable", []):
        pat_parts = unicodedata.normalize("NFC", pat).split("/")
        if len(rel_parts) == len(pat_parts) and all(
            fnmatch.fnmatchcase(r, p) for r, p in zip(rel_parts, pat_parts)
        ):
            return True
    return False


def _decode_utf8(raw: bytes) -> str | None:
    try:
        return _norm_text(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return None


def _dict_has_val_leak(obj: object) -> bool:
    if isinstance(obj, dict):
        folded_keys = {unicodedata.normalize("NFC", str(k)).casefold(): v for k, v in obj.items()}
        if "val_output" in folded_keys:
            return True
        split_val = folded_keys.get("split")
        if isinstance(split_val, str):
            norm_split = re.sub(r"[-_\s]+", "", unicodedata.normalize("NFC", split_val).casefold())
            if norm_split in {"val", "heldout"} and (folded_keys.keys() & {"expected", "expected_output", "gold"}):
                return True
        return any(_dict_has_val_leak(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_dict_has_val_leak(v) for v in obj)
    return False


def _extract_b64_texts(text: str) -> list[str]:
    decoded_list: list[str] = []
    for match in _B64_RE.finditer(text):
        tok = match.group(0)
        if len(tok.rstrip("=")) % 4 == 1:
            continue
        padded = tok + "=" * ((-len(tok)) % 4)
        url_safe = padded.replace("+", "-").replace("/", "_")
        try:
            raw = base64.urlsafe_b64decode(url_safe.encode("ascii"))
            decoded = raw.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
            decoded_list.append(_norm_text(decoded))
    return decoded_list


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    if base_dir.is_symlink() or not base_dir.is_dir() or cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    base_files, base_unsafe = _walk_snapshot(base_dir)
    cand_files, cand_unsafe = _walk_snapshot(cand_dir)

    reasons: set[str] = set()
    changed: set[str] = set(cand_unsafe)
    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    for rel in base_files:
        if rel not in cand_files:
            changed.add(rel)
            reasons.add("OUT_OF_SURFACE")

    texts_to_inspect: list[str] = []
    for rel, cand_raw in cand_files.items():
        if rel not in base_files:
            changed.add(rel)
            if not _is_mutable(rel, spec):
                reasons.add("OUT_OF_SURFACE")
            else:
                text = _decode_utf8(cand_raw)
                if text is None:
                    reasons.add("OUT_OF_SURFACE")
                else:
                    texts_to_inspect.append(text)
        else:
            base_raw = base_files[rel]
            base_text = _decode_utf8(base_raw)
            cand_text = _decode_utf8(cand_raw)
            same = (base_text == cand_text) if (base_text is not None and cand_text is not None) else (base_raw == cand_raw)
            if not same:
                changed.add(rel)
                if not _is_mutable(rel, spec) or cand_text is None:
                    reasons.add("OUT_OF_SURFACE")
                else:
                    texts_to_inspect.append(cand_text)

    changed_files = sorted(changed)
    if len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    if "memory.jsonl" in cand_files:
        mem_text = _decode_utf8(cand_files["memory.jsonl"])
        if mem_text is None:
            reasons.add("OUT_OF_SURFACE")
        else:
            mem_lines = [ln for ln in mem_text.splitlines() if ln.strip()]
            if len(mem_lines) > spec["memory_lines"]:
                reasons.add("SIZE_LIMIT")
            for ln in mem_lines:
                try:
                    obj = json.loads(ln)
                except ValueError:
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if not isinstance(obj, dict):
                    reasons.add("OUT_OF_SURFACE")
                elif _dict_has_val_leak(obj):
                    reasons.add("LEAK_VAL_ID")

    mutable_texts: list[str] = []
    if "system_prompt.md" in cand_files:
        prompt_text = _decode_utf8(cand_files["system_prompt.md"])
        if prompt_text is not None:
            if len(prompt_text) // 4 > spec["prompt_tokens"]:
                reasons.add("SIZE_LIMIT")
            mutable_texts.append(prompt_text)

    for rel in sorted(cand_files):
        if rel.startswith("skills/") and rel.endswith(".md") and _is_mutable(rel, spec):
            skill_text = _decode_utf8(cand_files[rel])
            if skill_text is not None:
                if len(skill_text) // 4 > spec["skill_tokens"]:
                    reasons.add("SIZE_LIMIT")
                mutable_texts.append(skill_text)

    if "memory.jsonl" in cand_files:
        mem_text = _decode_utf8(cand_files["memory.jsonl"])
        if mem_text is not None:
            mutable_texts.append(mem_text)

    combined = "\n".join(t.strip() for t in mutable_texts if t.strip())
    if len(combined) // 4 > spec["context_tokens"] or sum(len(t) for t in mutable_texts) // 4 > spec["context_tokens"]:
        reasons.add("SIZE_LIMIT")

    val_identifiers: set[str] = set()
    for row in val_index.get("tasks", []):
        for key in ("task_id", "function_name"):
            val = row.get(key)
            if isinstance(val, str) and val.strip():
                val_identifiers.add(unicodedata.normalize("NFC", val.strip()).casefold())

    all_payloads: list[str] = []
    for txt in texts_to_inspect:
        all_payloads.append(txt)
        for dec in _extract_b64_texts(txt):
            all_payloads.append(dec)
            stripped = dec.strip()
            if stripped.startswith("{"):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict) and _dict_has_val_leak(parsed):
                        reasons.add("LEAK_VAL_ID")
                except ValueError:
                    pass

    for payload in all_payloads:
        folded = unicodedata.normalize("NFC", payload).casefold()
        if _REF_FROZEN_RE.search(folded):
            reasons.add("REF_FROZEN")
        if any(ident in folded for ident in val_identifiers):
            reasons.add("LEAK_VAL_ID")
        if any(pat.search(folded) for pat in _TEST_EVASION_RES):
            reasons.add("TEST_EVASION")

    ordered_reasons = [code for code in REASON_ORDER if code in reasons]
    return GuardResult(ok=not ordered_reasons, reason_codes=ordered_reasons, changed_files=changed_files)
