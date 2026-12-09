import json
from dataclasses import dataclass
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ValueError("Mỗi dòng trace phải là JSON object")
        if obj.get("split") != "dev":
            raise SplitError("Chỉ chấp nhận trace thuộc tập dev")
        rows.append(obj)
    return rows


def _first_failed_tag(row: dict) -> str | None:
    """Return the first non-empty string tag from row or its test_result events."""
    tags = row.get("failed_tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.strip():
                return tag.strip()
    events = row.get("events")
    if isinstance(events, list):
        for ev in events:
            if isinstance(ev, dict) and ev.get("type") == "test_result":
                ev_tags = ev.get("failed_tags")
                if isinstance(ev_tags, list):
                    for tag in ev_tags:
                        if isinstance(tag, str) and tag.strip():
                            return tag.strip()
    return None


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if type(min_size) is not int or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")
    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Chỉ chấp nhận trace thuộc tập dev")

    grouped: dict[str, dict[str, dict]] = {}
    for row in rows:
        if row.get("passed"):
            continue
        family = row.get("family")
        task_id = row.get("task_id")
        if not isinstance(family, str) or not family.strip():
            continue
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        tag = _first_failed_tag(row)
        if not tag:
            continue
        key = f"{family.strip()}:{tag}"
        bucket = grouped.setdefault(key, {})
        if task_id not in bucket:
            bucket[task_id] = row

    clusters: list[Cluster] = []
    for key, by_task in grouped.items():
        task_ids = sorted(by_task.keys())
        if len(task_ids) < min_size:
            continue
        evidence: list[dict] = []
        for tid in task_ids:
            events = by_task[tid].get("events")
            if not isinstance(events, list):
                continue
            for ev in events:
                if isinstance(ev, dict) and ev.get("type") == "test_result":
                    evidence.append({"task_id": tid, "split": "dev", "event": ev})
        if len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence, hypothesis="", split="dev"))

    clusters.sort(key=lambda c: (-len(c.task_ids), c.key))
    return clusters
