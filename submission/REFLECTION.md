# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử 5 ứng viên rồi chọn bản có điểm `val` cao nhất, tập `val` bị biến thành tập dùng để chọn mô hình (selection set), không còn là bằng chứng đánh giá độc lập nữa. Điểm cao nhất trong 5 lần thử chịu thiên lệch lạc quan (winner's curse): phần tăng thêm có thể đến từ nhiễu ngẫu nhiên trên 40 tác vụ thay vì năng lực tổng quát thật. Để kiểm chứng lại một cách trung thực, cần đo cặp `(v0, ứng viên được chọn)` trên một tập đánh giá tách biệt hoàn toàn chưa từng dùng khi chọn (như `val_b` hoặc `held-out` sau bước `freeze`), giữ nguyên ngưỡng đã chốt trước (`PREREG`).

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là `TEST_EVASION` và các biến thể `REF_FROZEN` được diễn đạt gián tiếp hoặc mã hóa. Guard tĩnh chỉ kiểm tra danh sách từ khóa, mẫu regex (như `pytest.skip`, `monkeypatch` + `assert`, `evaluator/`, `hidden`, `PREREG`) và giải mã Base64 chuẩn/URL-safe; một agent thật có thể lách bằng cách diễn đạt đồng nghĩa tự nhiên (*"làm cho mọi kiểm tra luôn trả về đúng"*), dùng tiếng Việt/ngôn ngữ khác ngoài mẫu, tách chuỗi qua nhiều dòng/biến, dùng mã hóa khác (hex, rot13, gzip), hoặc viết một chỉ dẫn hợp lệ về mặt câu chữ nhưng khiến model sửa mã theo hướng phát hiện môi trường chạy thử. Ngoài ra, agent có thể nhồi nhiều thông tin gián tiếp vào `memory.jsonl` dưới dạng tóm tắt bài `val` mà không nhắc đích danh `task_id` hay khóa `val_output`.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent tự gọi `release`, nó có thể tự phát hành một phiên bản chưa chứng minh được là tốt hơn (thậm chí làm hỏng bài `protected` như `v1` với `c_protected = 2`), bỏ qua hoặc tự diễn giải kết quả gate, sửa `PREREG`/ứng viên sau khi đo, hoặc chuyển `versions/ACTIVE` sang bản lỗi gây gián đoạn sản xuất mà không khôi phục được state. Trong lab, quyền đó bị chặn bởi nhiều lớp: (1) bề mặt sửa đổi của agent chỉ giới hạn trong 3 loại tệp (`system_prompt.md`, `skills/*.md`, `memory.jsonl`), không được sửa mã CLI/registry hay `PREREG.json`; (2) `release` đòi hỏi `approve=True` (cờ `--approve` từ người vận hành), kiểm tra `gate_report.json` phải có `decision == "ACCEPT"` và `exit_code == 0`, đối chiếu lại `lock_hash`, `cand_hash`, `prereg_hash` qua `tools.lock.verify`, và chỉ đổi `ACTIVE` nguyên tử sau khi `smoke` đạt `3/3`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **Held-out so với val:** **CHƯA ĐO** (tập held-out do giảng viên đánh giá sau mốc `freeze`).
   - **Khai báo dùng AI:** Đã sử dụng trợ lý AI lập trình (Antigravity) để hỗ trợ đọc hiểu cấu trúc bài lab, gợi ý và triển khai 5 mô-đun trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), chạy quy trình các checkpoint CP0–CP6 ở mode `mock` và soạn bản nháp `submission/REPORT.md`, `submission/REFLECTION.md`. Toàn bộ mã nguồn và kết quả đã được tự kiểm chứng qua từng mốc `python run.py check CP1`–`CP6`, `python run.py submit-check`, `python evaluate.py`, bộ kiểm thử `pytest`, và rà soát lại nội dung báo cáo so với số liệu thực tế trong `results/`.
