import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow, is_hash
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def _parse_branch(rows: list[dict], expected_version: str, expected_config_hash: str, lock: dict) -> dict[str, TraceRow]:
    if not isinstance(rows, list):
        raise EvidenceError("Trace phải là danh sách")
    tasks = lock["tasks"]
    if len(rows) != len(tasks):
        raise EvidenceError("Số dòng trace không khớp số tác vụ đã khóa")

    parsed: dict[str, TraceRow] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise EvidenceError("Mỗi dòng trace phải là JSON object")
        try:
            trace = TraceRow.from_dict(row)
        except (TypeError, ValueError, KeyError) as exc:
            raise EvidenceError(f"Dòng trace không hợp lệ: {exc}") from exc

        if type(trace.pair_order) is not int or trace.pair_order < 0:
            raise EvidenceError("pair_order phải là số nguyên không âm")
        if trace.task_id in parsed:
            raise EvidenceError(f"Trùng task_id trong trace: {trace.task_id}")
        if trace.task_id not in tasks:
            raise EvidenceError(f"task_id ngoài khóa: {trace.task_id}")
        if trace.split != "val":
            raise EvidenceError(f"Sai split: {trace.split}")
        if trace.version != expected_version:
            raise EvidenceError(f"Sai version {trace.version}, cần {expected_version}")
        if trace.config_hash != expected_config_hash:
            raise EvidenceError("config_hash không khớp khóa")
        if trace.evaluator_hash != lock["evaluator_hash"]:
            raise EvidenceError("evaluator_hash không khớp khóa")
        if trace.budget_hash != lock["budget_hash"]:
            raise EvidenceError("budget_hash không khớp khóa")
        if trace.lock_hash != lock["lock_hash"]:
            raise EvidenceError("lock_hash không khớp khóa")

        meta = tasks[trace.task_id]
        if trace.task_hash != meta["sha256"]:
            raise EvidenceError(f"task_hash không khớp cho {trace.task_id}")
        if trace.family != meta["family"]:
            raise EvidenceError(f"family không khớp cho {trace.task_id}")
        if trace.protected is not meta["protected"]:
            raise EvidenceError(f"protected không khớp cho {trace.task_id}")

        call_ids = trace.usage.get("call_ids")
        if (
            not isinstance(call_ids, list)
            or not 1 <= len(call_ids) <= 3
            or any(not isinstance(cid, str) or not cid.strip() for cid in call_ids)
            or len(set(call_ids)) != len(call_ids)
        ):
            raise EvidenceError(f"usage.call_ids không hợp lệ ở {trace.task_id}")

        parsed[trace.task_id] = trace

    if set(parsed) != set(tasks):
        raise EvidenceError("Tập task_id không khớp danh sách đã khóa")
    return parsed


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict):
        raise EvidenceError("Lock phải là dict")
    tasks = lock.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Lock thiếu danh sách tác vụ")
    for hkey in ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash"):
        if not is_hash(lock.get(hkey)):
            raise EvidenceError(f"Lock thiếu hash hợp lệ: {hkey}")

    base_map = _parse_branch(base, "v0", lock["base_hash"], lock)
    cand_map = _parse_branch(cand, "v1", lock["cand_hash"], lock)

    all_traces = list(base_map.values()) + list(cand_map.values())
    first = all_traces[0]
    if not isinstance(first.run_id, str) or not first.run_id.strip():
        raise EvidenceError("Thiếu run_id hợp lệ")
    ref_sig = (first.mode, first.model, first.seed, first.run_id)
    for trace in all_traces[1:]:
        if (trace.mode, trace.model, trace.seed, trace.run_id) != ref_sig:
            raise EvidenceError("Hai nhánh không cùng mode, model, seed hoặc run_id")

    for i, tid in enumerate(sorted(tasks)):
        exp_base, exp_cand = (2 * i, 2 * i + 1) if i % 2 == 0 else (2 * i + 1, 2 * i)
        if base_map[tid].pair_order != exp_base or cand_map[tid].pair_order != exp_cand:
            raise EvidenceError(f"Sai pair_order tại tác vụ {tid}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_map = {row["task_id"]: row for row in base}
    cand_map = {row["task_id"]: row for row in cand}
    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_map):
        row0 = base_map[tid]
        row1 = cand_map[tid]
        p0 = bool(row0["passed"])
        p1 = bool(row1["passed"])
        is_prot = tid in protected
        if p0 and p1:
            n11 += 1
        elif (not p0) and p1:
            b += 1
            flips.append({"task_id": tid, "family": row0["family"], "direction": "b", "protected": is_prot})
        elif p0 and (not p1):
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({"task_id": tid, "family": row0["family"], "direction": "c", "protected": is_prot})
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(m, i) for i in range(k + 1))
    if m <= 1000:
        return min(1.0, (2 * tail) / (1 << m))
    return min(1.0, 2.0 * math.exp(math.log(tail) - m * math.log(2.0)))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []
    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Mức tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài hồi quy c = {stats['c']} vượt ngưỡng {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected hồi quy c_protected = {stats['c_protected']} vượt ngưỡng {prereg['max_protected_broken']}"
        )
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Mức tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%"
        )
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p = {stats['p_value']:.4f} vượt ngưỡng alpha = {prereg['alpha']}")

    if reasons:
        return ("REJECT", reasons)
    return ("ACCEPT", ["Đạt mọi ngưỡng đã khóa"])
