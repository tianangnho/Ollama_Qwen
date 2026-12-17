# -*- coding: utf-8 -*-
"""
Test mục 14 (T10): lọc suy nghĩ lọt vào content (agent/core.py) + chạy test node cho LocChat (agent.js).

Chạy:  python -m unittest discover -s tests -p test_loc_suy_nghi.py -v      (trong thư mục Ollama_Qwen)
       (node: node --test tests/test_loc_chat.js; không có node thì phần đó tự bỏ qua)
"""
import os
import shutil
import subprocess
import sys
import unittest

THU_MUC_TEST = os.path.dirname(os.path.abspath(__file__))
THU_MUC_GOC = os.path.dirname(THU_MUC_TEST)
for p in (THU_MUC_GOC, THU_MUC_TEST):
    if p not in sys.path:
        sys.path.insert(0, p)

from agent import core  # noqa: E402
import test_core as tc  # noqa: E402  (Ollama giả, tool giả)

# template qwen3:4b (Thinking-2507) rút gọn: luôn mở <think>, không đọc .Think
TPL_LUON_NGHI = '{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant\n<think>\n{{ end }}'
# template qwen3 lai: think:false -> chèn khối think rỗng
TPL_LAI = '{{ if and $.IsThinkSet (not $.Think) -}}\n<think>\n\n</think>\n\n{{ end -}}'


class TestTachSuyNghi(unittest.TestCase):
    def test_moi_coi(self):
        # Ollama đã đặt <think> trong prompt, model chỉ in thẻ đóng (qwen3:4b, think:false)
        sn, tl = core.tach_suy_nghi("Okay, the user greeted me.\n</think>\n\nChào bạn! 😊")
        self.assertEqual(sn, "Okay, the user greeted me.")
        self.assertEqual(tl, "Chào bạn! 😊")

    def test_khoi_day_du_va_chua_dong(self):
        self.assertEqual(core.tach_suy_nghi("<think>a</think>\n<think>b</think>Xin chào"), ("a\n\nb", "Xin chào"))
        self.assertEqual(core.tach_suy_nghi("  <think>đang nghĩ"), ("đang nghĩ", ""))
        self.assertEqual(core.tach_suy_nghi("<think></think>Xin chào"), ("", "Xin chào"))

    def test_khong_dong_cham_noi_dung_thuong(self):
        for s in ("Xin chào", "", "Dùng thẻ `</think>` để đóng", "Câu trả lời có <think> ở giữa"):
            self.assertEqual(core.tach_suy_nghi(s), ("", s))
        self.assertEqual(core.tach_suy_nghi(None), ("", ""))

    def test_bo_tach_stream(self):
        bo = core._BoTachNghi()
        nghi, noi = [], []
        for manh in ["<thi", "nk>Okay ", "let me</th", "ink>\n\nXin ", "chào!"]:
            a, b = bo.them(manh)
            nghi.append(a)
            noi.append(b)
        a, b = bo.them("", het=True)
        nghi.append(a)
        noi.append(b)
        self.assertEqual("".join(nghi), "Okay let me")
        self.assertEqual("".join(noi), "Xin chào!")
        self.assertNotIn("<", "".join(noi))

    def test_bo_tach_giu_dau_nho_hon(self):
        bo = core._BoTachNghi()
        self.assertEqual(bo.them("a <"), ("", "a "))
        self.assertEqual(bo.them(" b"), ("", "< b"))
        self.assertEqual(bo.them("", het=True), ("", ""))


class TestThongTinModel(unittest.TestCase):
    def setUp(self):
        self._cu = core._goi_json

    def tearDown(self):
        core._goi_json = self._cu

    def gia(self, d):
        core._goi_json = lambda duong_dan, du_lieu, timeout=20: d

    def test_luon_nghi(self):
        self.gia({"capabilities": ["completion", "tools", "thinking"], "template": TPL_LUON_NGHI})
        self.assertEqual(core._thong_tin_model("qwen3:4b"), (True, True))

    def test_lai_va_khong_nghi(self):
        self.gia({"capabilities": ["completion", "tools", "thinking"], "template": TPL_LAI})
        self.assertEqual(core._thong_tin_model("qwen3:8b"), (True, False))
        self.gia({"capabilities": ["completion", "tools"], "template": TPL_LUON_NGHI})
        self.assertEqual(core._thong_tin_model("qwen2.5:3b"), (True, False))
        self.gia({"capabilities": ["completion", "thinking"]})          # không có template -> không đoán
        self.assertEqual(core._thong_tin_model("x"), (False, False))
        self.gia({})
        self.assertEqual(core._thong_tin_model("x"), (True, False))
        self.assertTrue(core._model_co_tools("x"))

    def test_loi_mang(self):
        def loi(*a, **k):
            raise OSError("mất mạng")
        core._goi_json = loi
        self.assertEqual(core._thong_tin_model("x"), (True, False))


class TestVongLapLocNghi(tc.CoSo):
    def test_suy_nghi_lot_vao_content(self):
        self.ollama.kich_ban = [[{"content": "Okay, the user "}, {"content": "wants hi.\n</th"},
                                 {"content": "ink>\n\nXin chào!"}]]
        rid = core.bat_dau("Chào bạn")
        ds = self.chay_het(rid)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["tom_tat"], "Xin chào!")
        self.assertIs(self.ollama.yeu_cau[0]["think"], False)
        noi = "".join(s["chu"] for s in ds if s["loai"] == "noi_dung")
        nghi = "".join(s["chu"] for s in ds if s["loai"] == "suy_nghi")
        self.assertIn("Xin chào!", noi)
        self.assertNotIn("</think>", noi)
        self.assertIn("wants hi.", nghi)

    def test_lich_su_khong_co_suy_nghi(self):
        self.ollama.kich_ban = [[{"content": "<think>nghĩ</think>"}] + tc.goi("ghi_gia", {"ten": "a.txt"}),
                                tc.goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("Tạo a.txt")
        self.chay_het(rid)
        tro_ly = [m for m in self.ollama.yeu_cau[1]["messages"] if m["role"] == "assistant"]
        self.assertEqual(tro_ly[0]["content"], "")

    def test_model_luon_nghi_gui_think_true(self):
        cu = core._goi_json

        def gia(duong_dan, du_lieu, timeout=20):
            if duong_dan == "/api/show":
                return {"capabilities": ["completion", "tools", "thinking"], "template": TPL_LUON_NGHI}
            return cu(duong_dan, du_lieu, timeout)
        core._goi_json = gia
        try:
            self.ollama.kich_ban = [[{"thinking": "Okay..."}, {"content": "Xin chào!"}]]
            rid = core.bat_dau("Chào bạn")
            kt = self.ket_thuc(self.chay_het(rid))
        finally:
            core._goi_json = cu
        self.assertIs(self.ollama.yeu_cau[0]["think"], True)
        self.assertEqual(kt["tom_tat"], "Xin chào!")


@unittest.skipUnless(shutil.which("node"), "không có node")
class TestNodeLocChat(unittest.TestCase):
    def test_node(self):
        js = os.path.join(THU_MUC_TEST, "test_loc_chat.js")
        r = subprocess.run(["node", "--test", js], cwd=THU_MUC_GOC, capture_output=True, timeout=120)
        ra = (r.stdout + r.stderr).decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, ra)

    def test_node_check(self):
        for f in ("agent.js", os.path.join("tests", "test_loc_chat.js")):
            r = subprocess.run(["node", "--check", f], cwd=THU_MUC_GOC, capture_output=True, timeout=60)
            self.assertEqual(r.returncode, 0, (r.stdout + r.stderr).decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
