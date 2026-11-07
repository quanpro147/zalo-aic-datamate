"""Generic data/intent fixes found by public1000 revenue diagnostics (2026-11-06).

Each fix is a shop-wording rule, never a business or question ID:
- quantity-less bill adjustment rows (Voucher, "Dùng n điểm", "Phí ship") are not goods lines;
- "khách trả hết rồi" in a debt note is a payment, not a goods return;
- "khách mang trả" is a goods return;
- shorthand "đh" = đơn hàng, "cất hàng" / "đánh hàng" = nhập hàng.
"""
from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.cleaning import status_kind  # noqa: E402
from datamate.semantic import build_views  # noqa: E402
from datamate.metrics import _facts  # noqa: E402
from datamate.shorthand import expand_shorthand  # noqa: E402


def revenue(views):
    facts = _facts(views)
    return facts.loc[facts['order_id'].isin(views._metric_valid_ids), 'line_amount'].sum()


class AdjustmentRowTests(unittest.TestCase):
    def test_voucher_points_and_shipping_rows_are_not_goods(self):
        sales = pd.DataFrame({'order_id': ['A', 'A', 'A', 'A', 'B'],
                              'order date': pd.to_datetime(['2026-01-02'] * 5),
                              'status': ['completed'] * 5,
                              'product name': ['Sữa X', 'Voucher', 'Dùng 200 điểm', 'Phí ship', 'Bỉm Y'],
                              'qty': [1, None, None, None, 2],
                              'line amount': [100, -10, -20, 15, 50]})
        views = build_views({'sales': sales}, {})
        self.assertEqual(revenue(views), 150)
        self.assertEqual(views.report['adjustment_rows'], 3)
        self.assertEqual(sorted(views.adjustments['line_amount']), [-20, -10, 15])
        self.assertEqual(set(views.lines['product_name']), {'Sữa X', 'Bỉm Y'})

    def test_service_fee_and_goods_without_adjustment_words_stay(self):
        sales = pd.DataFrame({'order_id': ['A', 'A'], 'order date': pd.to_datetime(['2026-01-02'] * 2),
                              'status': ['completed'] * 2, 'product name': ['Trà', 'Phí phục vụ'],
                              'qty': [1, None], 'line amount': [30, 5]})
        self.assertEqual(revenue(build_views({'sales': sales}, {})), 35)

    def test_zero_quantity_tax_is_adjustment_but_zero_quantity_goods_stays(self):
        sales = pd.DataFrame({'order_id':['A','A','A'],'order date':pd.to_datetime(['2026-01-02']*3),
                              'status':['completed']*3,'product name':['Trà','VAT','Hàng tặng'],
                              'qty':[1,0,0],'line amount':[30,3,0]})
        views=build_views({'sales':sales},{})
        self.assertEqual(revenue(views),30)
        self.assertEqual(set(views.lines['product_name']),{'Trà','Hàng tặng'})


class StatusWordingTests(unittest.TestCase):
    def test_debt_payment_note_is_not_a_return(self):
        for text in ('ghi sổ, khách trả hết rồi', 'khách trả trước 200k', 'khách trả 500.000', 'khách trả tiền mặt'):
            self.assertEqual(status_kind(text), 'hoan_thanh', text)

    def test_goods_returns_still_detected(self):
        for text in ('khách mang trả', 'khách trả lại', 'trả lại hàng', 'Hoàn trả', 'khách trả', 'đã trả hàng'):
            self.assertEqual(status_kind(text), 'tra', text)

    def test_goods_counts_and_negated_returns_are_not_false_returns_or_payments(self):
        self.assertEqual(status_kind('khách trả 2 món'), 'tra')
        self.assertEqual(status_kind('khách trả thiếu 2 sản phẩm'), 'tra')
        self.assertEqual(status_kind('không mang trả hàng'), 'hoan_thanh')

    def test_note_payment_does_not_drop_revenue(self):
        sales = pd.DataFrame({'order_id': ['A', 'B'], 'order date': pd.to_datetime(['2026-01-02'] * 2),
                              'status': ['Thành công', 'Thành công'], 'note': ['ghi sổ, khách trả hết rồi', ''],
                              'product name': ['Trà', 'Cà phê'], 'qty': [1, 1], 'line amount': [30, 20]})
        self.assertEqual(revenue(build_views({'sales': sales}, {})), 50)


class ShorthandTests(unittest.TestCase):
    def test_expansions(self):
        self.assertEqual(expand_shorthand('Tuần trước tổng bnhiu đh z?'), 'Tuần trước tổng bnhiu đơn hàng z?')
        self.assertEqual(expand_shorthand('tong so dh bnhiu'), 'tong so đơn hàng bnhiu')
        self.assertEqual(expand_shorthand('tiệm cất hàng hết bao nhiêu tiền'), 'tiệm nhập hàng hết bao nhiêu tiền')
        self.assertEqual(expand_shorthand('quán đánh hàng về hết bao nhiêu'), 'quán nhập hàng về hết bao nhiêu')

    def test_no_partial_word_changes(self):
        for text in ('dhl giao', 'đhđ', 'khách đã lấy hàng', 'doanh thu tháng 1',
                     'sản phẩm DH giá bao nhiêu', 'khách cất hàng vào kho', 'phí cất hàng trong kho'):
            self.assertEqual(expand_shorthand(text), text)

    def test_agent_logs_expansion_and_routes_purchase_to_code(self):
        from unittest.mock import Mock
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_fast_path import FixedLLM, RULES, TABLES
        from datamate.agent import Agent
        from datamate.metrics import Intent
        from datamate.profiler import Profiler
        box = Mock()
        box.run.return_value = {'answer': None, 'error': 'RuntimeError: boom', 'stdout': ''}
        llm = FixedLLM(Intent('revenue', {'start': '2026-01-01', 'end': '2026-01-31'}))
        agent = Agent(llm, Profiler(TABLES, {'readme': ''}), box, RULES, pd.DataFrame(),
                      views=build_views(TABLES, {}), max_retries=0)
        result, log = agent.solve({'question': 'Tháng 1/2026 tiệm cất hàng hết bao nhiêu tiền?', 'as_of_date': '2026-01-31'})
        self.assertEqual(log['question_expanded'], 'Tháng 1/2026 tiệm nhập hàng hết bao nhiêu tiền?')
        self.assertEqual(log['question']['question'], 'Tháng 1/2026 tiệm cất hàng hết bao nhiêu tiền?')
        self.assertNotEqual(log['path'], 'fast', log)


if __name__ == '__main__':
    unittest.main()
