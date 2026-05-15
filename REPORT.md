# Lab Report — Day 27 Track 3: HITL PR Review Agent

**Sinh viên:** Lương Thanh Hậu - 2A202600115
**Ngày:** 2026-05-15  
**Môn:** AICB — VinUniversity

--

## 1. Tổng quan

Lab này xây dựng một **HITL (Human-in-the-Loop) PR Review Agent** sử dụng LangGraph
`interrupt()` kết hợp Streamlit UI. Agent tự động phân tích Pull Request, tự đánh giá
độ tự tin (confidence), rồi quyết định commit ngay, xin phê duyệt, hoặc leo thang hỏi
reviewer — tùy theo mức rủi ro của PR.

---

## 2. Kiến trúc hệ thống

### Flow

```
fetch_pr → analyze → route ─┬─ (≥ 73%)  auto_approve → commit
                             ├─ (58–72%) human_approval ─(interrupt)→ commit
                             └─ (< 58%)  escalate ─(interrupt)→ synthesize → commit
```

### Confidence routing

| Band | Ngưỡng | Hành động |
|---|---|---|
| Auto-approve | ≥ 73% | Agent commit ngay, không có HITL |
| Human approval | 58–72% | Pause, hiện diff + reasoning → Approve / Reject / Edit |
| Escalate | < 58% | Hỏi 2–4 câu cụ thể → synthesize lại → commit review tinh chỉnh |

### Stack

- **LangGraph** `interrupt()` + `AsyncSqliteSaver` (durable checkpointer)
- **LLM**: OpenAI `gpt-4o-mini` qua OpenAI API (hoặc OpenRouter)
- **Audit trail**: SQLite `audit_events` — mỗi bước ghi 1 row có đủ cột để query
- **UI**: Streamlit — action card + diff view + Approve/Reject/Edit buttons + escalation form
- **GitHub**: httpx gọi REST API trực tiếp để fetch diff và post comment

---

## 3. Deliverables đã hoàn thành

| # | Deliverable | File |
|---|---|---|
| 1 | HITL agent với LangGraph interrupt | `exercises/exercise_1–4_*.py` |
| 2 | Confidence-based routing (3 band) | `common/schemas.py` — thresholds + `ANALYZE_SYSTEM_PROMPT` |
| 3 | Streamlit approval UI | `app.py` |
| 4 | SQLite audit trail + replay | `common/db.py`, `audit/replay.py` |
| 5 | Unit tests (21 cases, no network) | `tests/` |
| 6 | A/B test — full-auto vs HITL | `scripts/ab_test.py`, `ab_results.json` |

---

## 4. A/B Test — Full-Auto vs HITL

### Thiết kế thực nghiệm

**Mục tiêu:** So sánh chất lượng review và mức độ an toàn khi agent hoàn toàn tự động
(không có human) với chế độ HITL.

**Test set:** 20 trường hợp = 10 lần × PR#1 (medium-risk) + 10 lần × PR#2 (high-risk).
Mỗi trường hợp phân tích bằng cùng 1 lần gọi LLM, rồi chia thành 2 nhánh:

- **Full-auto**: commit ngay tại confidence ban đầu, không có human nào tham gia.
- **HITL**: mô phỏng reviewer chuyên môn —
  - `human_approval` → auto-approve (confidence giữ nguyên)
  - `escalate` → cung cấp câu trả lời chuyên sâu về bảo mật → synthesize

**Định nghĩa metrics:**

| Metric | Ý nghĩa |
|---|---|
| Task success rate | % review có final confidence ≥ 65% (review đủ chất lượng) |
| Avg confidence | Confidence trung bình sau khi commit |
| Human intervention rate | % case có reviewer tham gia |
| User trust score | % case được validate (human check HOẶC auto_approve do confidence cao) |

### Kết quả (20 test cases thực, gpt-4o-mini)

#### Bảng tổng hợp

| Metric | Full-Auto | HITL | Chênh lệch |
|---|---|---|---|
| **Task success rate** | 50.0% | **70.0%** | +20 pp |
| Avg final confidence | 60.4% | 59.9% | ≈ |
| Std dev confidence | 7.0% | 15.6% | HITL biến động hơn (synthesis) |
| Human intervention rate | 0.0% | **100.0%** | +100 pp |
| **User trust score** | 0.0% | **100.0%** | +100 pp |

#### Breakdown theo PR

| PR | Mode | Avg conf | Success rate | Ghi chú |
|---|---|---|---|---|
| PR#1 (medium-risk) | Full-Auto | 66.8% | 100% | Confidence ổn định ở 65–68% |
| PR#1 (medium-risk) | HITL | 66.8% | 100% | Như full-auto nhưng có human validation |
| PR#2 (high-risk) | Full-Auto | 54.0% | **0%** | Tất cả 10 trường hợp đều dưới ngưỡng 65% |
| PR#2 (high-risk) | HITL | 53.0% | **40%** | 4/10 tăng lên ≥ 65% sau synthesis |

### Phân tích

**1. Trust score (0% → 100%) là chỉ số quan trọng nhất.**  
Full-auto commit tất cả PR — kể cả PR#2 chứa MD5 password hashing, SQL injection,
token lưu plaintext — mà không có human nào xem xét. HITL đảm bảo mọi PR có rủi ro
trung bình hoặc cao đều được reviewer validate.

**2. PR#1: cả hai mode cho kết quả như nhau về outcome.**  
PR "add task priority field" chỉ có 1 câu hỏi mở (migration schema). Full-auto commit
đúng, HITL approve đúng. Sự khác biệt là HITL tạo ra **audit trail có reviewer_id**
— tăng accountability mà không thêm overhead lớn.

**3. PR#2 (high-risk): kết quả synthesis biến động lớn (std = 15.6%).**  
Confidence sau synthesis dao động từ 30% đến 75%. Đây là hành vi **đúng về mặt
logic**: khi reviewer trả lời "MD5 là vấn đề thực sự, cần fix trước khi merge" mà
không cam kết sửa ngay, LLM đôi khi đúng đắn **giữ nguyên hoặc giảm confidence** —
tức là tiếp tục escalate chứ không giả vờ an toàn. Đây là dấu hiệu model đang
reasoning thực sự, không rubber-stamp.

**4. Full-auto task success rate chỉ 50%.**  
PR#1 thành công 100% (10/10), PR#2 thất bại 100% (0/10 — tất cả dưới 65%). Full-auto
"may mắn" với PR dễ và "thất bại có hệ thống" với PR nguy hiểm — đúng như kỳ vọng.

### Kết luận A/B Test

HITL cải thiện **task success rate +20 pp** và đặc biệt **trust score +100 pp** so
với full-auto. Với các PR có rủi ro bảo mật, full-auto commit toàn bộ mà không có
human check — đây là rủi ro hệ thống không thể chấp nhận trong production. HITL loại
bỏ rủi ro này mà không cần review 100% PR thủ công (PR confidence cao vẫn auto-approve).

---

## 5. Demo thực

### Review comment đã post lên GitHub

- **PR#2** (`VinUni-AI20k/PR-Demo/pull/2`) — escalate → Q&A (4 câu hỏi bảo mật) →
  synthesize (45% → 70%) → comment posted, `reviewer_id = quaghien`.

### Audit trail (thread `74bef5b4-...`)

```
fetch_pr   conf=0.00  risk=med   decision=pending     2097ms
analyze    conf=0.45  risk=high  decision=pending     7165ms
route      conf=0.45  risk=high  decision=escalate       0ms
escalate   conf=0.45  risk=high  decision=escalate       0ms  (before interrupt)
escalate   conf=0.45  risk=high  decision=escalate       0ms  (re-entry on resume)
escalate   conf=0.45  risk=high  decision=escalate       0ms  reviewer=quaghien
synthesize conf=0.70  risk=med   decision=pending    10357ms
commit     conf=0.70  risk=med   decision=approve     1637ms  reviewer=quaghien
```

Confidence tăng 45% → 70% sau khi synthesize với câu trả lời của reviewer.

---

## 6. Key Takeaways

1. **HITL là responsible deployment** — xây dựng trust incrementally dựa trên metrics
   thực, không phải dấu hiệu yếu kém. Full-auto với PR#2 commit code có SQL injection
   mà không có ai biết.

2. **Confidence calibration quan trọng hơn model mạnh** — gpt-4o-mini mặc định
   overconfident (PR#2 tự chấm 70%). `ANALYZE_SYSTEM_PROMPT` với anchor rõ ràng theo
   3 band giúp model tự hạ confidence đúng với rủi ro thực.

3. **Audit trail là compliance requirement** — bảng `audit_events` ghi `reviewer_id`,
   `confidence`, `decision` ở từng bước. Có thể query trực tiếp:
   ```sql
   SELECT * FROM audit_events WHERE risk_level = 'high' AND decision = 'auto';
   -- Dòng này KHÔNG được xuất hiện trong production
   ```

4. **Synthesis variance là tính năng, không phải bug** — khi expert Q&A xác nhận
   bug là thật và chưa sửa, LLM đúng đắn giảm confidence thay vì tăng. Hệ thống
   honest về giới hạn của mình.

---

## 7. Hướng mở rộng (Bonus)

- **Time-travel**: `app.aget_state_history()` replay từ checkpoint cũ với reviewer
  khác nhau — so sánh outcomes.
- **Auto-edit**: khi reviewer chọn "Edit", LLM tự rewrite review theo feedback.
- **Multi-reviewer fan-out**: dùng LangGraph `Send` API để gửi cùng câu hỏi cho 2
  reviewer song song, lấy consensus.
- **Confidence calibration dashboard**: plot `AVG(confidence)` vs
  `COUNT(decision='approve')` theo thời gian từ `audit_events`.
