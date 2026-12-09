import json
import shutil
from dataclasses import asdict
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.contracts import atomic_text
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def _collect_mutable_config(config_dir: Path) -> dict[str, str]:
    config: dict[str, str] = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir():
        for skill in sorted(skills_dir.glob("*.md")):
            if skill.is_file():
                config[f"skills/{skill.name}"] = skill.read_text(encoding="utf-8")
    memory_path = config_dir / "memory.jsonl"
    if memory_path.is_file():
        config["memory.jsonl"] = memory_path.read_text(encoding="utf-8")
    return config


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if type(max_cards) is not int or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm từ tập dev")
        for ev_entry in cluster.get("evidence", []):
            if isinstance(ev_entry, dict) and "split" in ev_entry and ev_entry["split"] != "dev":
                raise ValueError("Evidence trong card phải thuộc tập dev")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        events_summary: list[dict] = []
        for ev_entry in cluster.get("evidence", []):
            if not isinstance(ev_entry, dict):
                continue
            ev = ev_entry.get("event", ev_entry)
            if not isinstance(ev, dict):
                continue
            events_summary.append(
                {
                    "suite": ev.get("suite"),
                    "passed": ev.get("passed"),
                    "attempt": ev.get("attempt"),
                    "failed_tags": list(ev.get("failed_tags") or []),
                }
            )
        cards.append(
            {
                "key": cluster["key"],
                "count": len(cluster.get("task_ids", [])),
                "events": events_summary,
            }
        )

    payload = {
        "split": "dev",
        "cards": cards,
        "config": _collect_mutable_config(Path(config_dir)),
    }
    return [
        {
            "role": "system",
            "content": "Analyze dev failure cards and current config, then propose one focused JSON configuration change.",
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise ValueError("Thư mục ứng viên đã tồn tại")

    validated = parse_proposal(json.dumps(asdict(proposal), ensure_ascii=False))
    target_rel = Path(validated.target_file)
    if target_rel.is_absolute() or ".." in target_rel.parts:
        raise ValueError("Đường dẫn target_file không hợp lệ")

    src_file = base_dir / target_rel
    if validated.change_type == "edit_prompt":
        before = src_file.read_text(encoding="utf-8")
        after = validated.content
    elif validated.change_type == "add_skill":
        if src_file.exists():
            raise ValueError("Tệp skill đã tồn tại")
        before = ""
        after = validated.content
    elif validated.change_type == "add_memory":
        before = src_file.read_text(encoding="utf-8") if src_file.is_file() else ""
        new_lines = [line.strip() for line in validated.content.strip().splitlines() if line.strip()]
        prefix = before if (not before or before.endswith("\n")) else before + "\n"
        after = prefix + "\n".join(new_lines) + "\n"
    else:
        raise ValueError(f"Loại thay đổi không hỗ trợ: {validated.change_type}")

    if not after.strip() or after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
        raise ValueError("Thay đổi rỗng")

    shutil.copytree(base_dir, out_dir)
    atomic_text(out_dir / target_rel, after)
    write_candidate_record(out_dir, validated, before, after)
    return out_dir
