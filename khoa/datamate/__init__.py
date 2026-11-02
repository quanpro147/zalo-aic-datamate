"""DataMate agent — Zalo AI Challenge 2026.

Pipeline (xem khoa/README_KHOA.md):
  loader/cleaning  -> bảng sạch (asset engineering, OceanBase DataPilot)
  profiler         -> phân tích file dữ liệu (DS-STAR) + tóm tắt bảng, mẫu giá trị (SemEval)
  sop              -> phân loại câu hỏi, dự đoán kiểu đáp án, SOP/định nghĩa chỉ tiêu đã kiểm chứng
  agent            -> Planner(9B) -> Plan-Verifier(4B) -> Coder(9B, <=5 lần) -> Verifier(4B)
                      -> (chỉ khi cần) ứng viên thứ 2 + Selector (CHASE-SQL)
"""
