# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode: `mock` (offline, 0 USD, 104 lượt gọi LLM được ghi trong `results/llm_usage.jsonl` và cache trong `results/llm_cache/`). Nhãn model trong cấu hình/trace: `qwen/qwen3-coder-30b-a3b-instruct`. |
| Lý do chọn ngưỡng trước val | Chốt các ngưỡng chuẩn trước khi thấy kết quả val: `min_net_gain = 4` (tương ứng cải thiện ròng ≥ +10 pp trên 40 cặp) để đảm bảo mức tăng đủ rõ; `max_broken = 2` giới hạn số bài hồi quy tránh tăng ròng che khuất lỗi mới; `max_protected_broken = 0` và `max_critical = 0` bảo vệ tuyệt đối nhóm bài quan trọng và ngăn lỗi hạ tầng/timeout; `max_token_increase_pct = 20` ngăn nhồi ngữ cảnh quá mức; `require_significance = false` với `alpha = 0,10` vẫn ghi nhận McNemar exact p và CI 90 % nhưng phù hợp cỡ mẫu nhỏ `n = 40`; `smoke_required = 3` đảm bảo bản phát hành/khôi phục vượt 3/3 smoke test. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không dùng ứng viên mẫu (`used_example: false`) và không sửa tay sau khi sinh (`edited_by_human: false`). Ứng viên `v1` được tạo từ `submission/idea.json` qua `python run.py propose` trước khi khóa bằng `python run.py lock`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 6f82df2fcec1208892f2089200cd7322d52efb305b8e5ca3e8a8aa4e42682851 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 12.5 pp |
| Dự đoán Δtoken | 5.5 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 9 / 3 / 11 |
| Hồi quy protected | 2 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1460 |
| Khoảng tin cậy 90 % | 0,00 đến 27,50 pp |
| Δtoken | 5,88 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Câu thêm vào cuối `system_prompt.md` (*"For chunking, keep the final partial batch, and raise ValueError on empty input or nonpositive chunk size."*) dựa trực tiếp vào 3 tác vụ cụm `chunk:edge_empty` trong tập `dev`: `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`. Trong trace `results/runs/v0-dev.jsonl`, cả 3 bài đều đạt test công khai ở attempt 1 (ví dụ `chunk_invoices_f227677edf([3, 1, 4], 2) == [[3, 1], [4]]`) nhưng trượt `evaluator` với thẻ `edge_empty`; đối chiếu `issue.md` và `src/minilib.py` của 3 bài cho thấy hợp đồng yêu cầu giữ lô lẻ cuối đồng thời từ chối đầu vào rỗng và `size <= 0`, điều mà `v0/system_prompt.md` chưa nhắc tới. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định: **REJECT** (mã thoát `1`). Mặc dù `b - c = 9 - 3 = 6 >= 4` (`min_net_gain`), `critical = 0 <= 0` (`max_critical`) và `Δtoken = +5,88 % <= 20 %` (`max_token_increase_pct`), ứng viên `v1` vẫn bị từ chối vì vi phạm 2 ngưỡng đã khóa trong `PREREG.json`: (1) `"Số bài hồi quy c = 3 vượt ngưỡng 2"` vi phạm `max_broken = 2`; (2) `"Số bài protected hồi quy c_protected = 2 vượt ngưỡng 0"` vi phạm `max_protected_broken = 0`. Do đó `ACTIVE` được giữ nguyên ở `v0` (không chạy `release`), đồng thời `rollback-drill` và `freeze` đã xác nhận `v0` ổn định (`smoke 3/3`). |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass:** dự đoán `+12,5 pp` (dựa trên kỳ vọng sửa nhóm `chunk` chiếm 1/8 họ bài), thực đo `+15,00 pp` (`v0` đạt 20/40 = 50,0 %, `v1` đạt 26/40 = 65,0 %; `b = 9, c = 3`; khoảng tin cậy 90 % bootstrap `[0,00; 27,50] pp`, `p = 0,1460`). Mức tăng thực tế cao hơn dự đoán nhưng kèm theo 3 bài hồi quy ngoài nhóm `chunk`. **Δtoken:** dự đoán `+5,5 %` (ước lượng ~25 token thêm vào prompt trên nền trung bình 460,25 token/bài ở dev), thực đo `+5,88 %` (từ `466,55` lên `493,975` token/tác vụ trên val), sát với dự đoán. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Tổng cộng có **12 cặp đổi kết quả** (`b = 9`, `c = 3`) theo `results/gate_report.json`: **Cải thiện (`b = 9`):** 4 bài `chunk` (`val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), 1 bài `merge_config` (`val-merge-config-ab1d9cd77f`), 1 bài `normalize_name` (`val-normalize-name-9e8f1ddaab`), 1 bài `paginate` (`val-paginate-2f5a39369a`), 1 bài `parse_ts` (`val-parse-ts-8ddd7cdd5c`), 1 bài `round_money` (`val-round-money-a9c0827bec`). **Hồi quy / bị làm hỏng (`c = 3`, trong đó `c_protected = 2`):** `val-merge-config-47b56aaf6e` (họ `merge_config`, **protected**), `val-merge-config-70676c0963` (họ `merge_config`), và `val-parse-ts-72cdfc2e4b` (họ `parse_ts`, **protected**). Điều này cho thấy thay đổi ở `system_prompt.md` đã giải quyết tốt nhóm `chunk`, nhưng làm xáo trộn hành vi trên các họ khác (`merge_config`, `parse_ts`), đặc biệt làm hỏng 2 bài `protected`. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Cỡ mẫu `val` nhỏ (`n = 40`, chỉ có 8 bài `protected`), khiến mỗi bài đổi kết quả tương ứng tới `2,5 pp` và khoảng tin cậy 90 % rất rộng (`[0,00; 27,50] pp`, `McNemar exact p = 0,1460 > 0,10` nên chưa đạt ý nghĩa thống kê ở mức α = 0,10 dù Δpass là +15 pp). Ngoài ra, nếu người làm thử nhiều biến thể rồi chọn ứng viên có điểm `val` cao nhất sẽ phát sinh thiên lệch lựa chọn (winner's curse / overfitting vào `val`), khiến kết quả `val` không còn là ước lượng không chệch trên tập mới. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (tập held-out do giảng viên chấm sau mốc `freeze` trên `v0` và ứng viên đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Vì `v1` bị **REJECT**, giữ nguyên `ACTIVE = v0` (đã xác nhận bằng `rollback-drill` và `FREEZE.json`). Ở vòng lặp tiếp theo trên workspace mới (hoặc sau khi tạo nhánh sạch từ `v0` và khóa `PREREG` mới), không sửa prompt một cách chung chung ảnh hưởng sang `merge_config` và `parse_ts`; thay vào đó thử tách chỉ dẫn theo dạng **skill chuyên biệt** (`add_skill`, ví dụ `skills/chunking.md`) hoặc dùng ví dụ biên rõ phạm vi hơn để chỉ tác động vào họ `chunk` (hoặc giải quyết thêm `dedupe:edge_order` / `moving_average:edge_window` từng bước một). Sau đó kiểm chứng lại bằng `guard`, khóa ứng viên trước khi chạy `val` ghép cặp, và đối chiếu xem `c` có giảm xuống `<= 2` và `c_protected = 0` hay không, đồng thời theo dõi `held-out` để tránh overfit vào `val`. |
