# -*- coding: utf-8 -*-
"""
Test cho agent/core.py (T1). Chỉ dùng thư viện chuẩn.
- Ollama giả: http.server trả NDJSON theo kịch bản.
- Tool giả + safety giả (không phụ thuộc T2–T5).

Chạy:  python -m unittest tests.test_core -v      (trong thư mục Ollama_Qwen)
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

THU_MUC_GOC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if THU_MUC_GOC not in sys.path:
    sys.path.insert(0, THU_MUC_GOC)

from agent import core  # noqa: E402
from agent.kieu import NHOM_CHAY, NHOM_DOC, NHOM_GHI, LoiTool, ToolDef, loi, ok  # noqa: E402


# ---------------------------------------------------------------------------
# Ollama giả
# ---------------------------------------------------------------------------
class OllamaGia(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _XuLyOllama)
        self.kich_ban = []        # mỗi phần tử: list các message (dict) hoặc {"http": ma, "error": "..."}
        self.yeu_cau = []         # body các lần gọi /api/chat
        self.capabilities = ["completion", "tools"]
        self.khoa = threading.Lock()

    def handle_error(self, request, client_address):
        pass  # core cắt kết nối khi bấm Dừng -> ghi tiếp bị lỗi, bình thường

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.server_address[1]


class _XuLyOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _gui(self, ma, d):
        data = json.dumps(d).encode("utf-8")
        self.send_response(ma)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            return self._gui(200, {"capabilities": self.server.capabilities})
        if self.path != "/api/chat":
            return self._gui(404, {"error": "không có"})
        with self.server.khoa:
            self.server.yeu_cau.append(body)
            kb = self.server.kich_ban.pop(0) if self.server.kich_ban else [{"content": "Hết kịch bản."}]
        if callable(kb):
            kb = kb(body)
        if isinstance(kb, dict) and "http" in kb:
            return self._gui(kb["http"], {"error": kb.get("error", "lỗi")})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for msg in kb:
            if "_ngu" in msg:
                time.sleep(msg["_ngu"])
                continue
            m = {"role": "assistant", "content": ""}
            m.update(msg)
            self.wfile.write((json.dumps({"model": body.get("model"), "message": m, "done": False}) + "\n").encode())
            self.wfile.flush()
        self.wfile.write((json.dumps({"model": body.get("model"), "message": {"role": "assistant", "content": ""},
                                      "done": True}) + "\n").encode())


def goi(ten, args):
    return [{"tool_calls": [{"function": {"name": ten, "arguments": args}}]}]


def chu(s):
    return [{"content": s}]


# ---------------------------------------------------------------------------
# Safety giả
# ---------------------------------------------------------------------------
class SafetyGia:
    nhat_ky = []

    @staticmethod
    def duong_dan_an_toan(goc, p, *, ghi=False):
        goc = os.path.realpath(goc)
        dd = os.path.realpath(os.path.join(goc, p))
        if os.path.commonpath([goc, dd]) != goc:
            raise LoiTool("Ngoài thư mục làm việc: " + p, ma="bi_cam")
        return dd

    @staticmethod
    def kiem_tra(tool, args, ctx):
        if "cam" in json.dumps(args, ensure_ascii=False):
            return {"hanh_dong": "cam", "ly_do": "Lệnh bị cấm"}
        if tool.nhom in (NHOM_DOC, NHOM_GHI):
            return {"hanh_dong": "cho_phep", "ly_do": ""}
        if tool.nhom in (ctx.cai_dat.get("agent_tu_duyet") or []):
            return {"hanh_dong": "cho_phep", "ly_do": ""}
        return {"hanh_dong": "can_duyet", "ly_do": "Chạy lệnh trên máy bạn: " + str(args.get("lenh"))}

    @classmethod
    def audit(cls, run_id, su_kien):
        cls.nhat_ky.append((run_id, su_kien))

    @staticmethod
    def rut_gon(chu, toi_da):
        return chu[:toi_da]


# ---------------------------------------------------------------------------
# Tool giả
# ---------------------------------------------------------------------------
DA_CHAY = []


def _ghi_gia(args, ctx):
    p = os.path.join(ctx.goc, args["ten"])
    with open(p, "w", encoding="utf-8") as f:
        f.write(args.get("noi_dung", "xin chào"))
    DA_CHAY.append(("ghi_gia", args))
    return ok("Đã ghi " + args["ten"], files=[args["ten"]])


def _chay_gia(args, ctx):
    DA_CHAY.append(("chay_gia", args))
    return ok("Đã chạy: " + args.get("lenh", ""))


def _loi_gia(args, ctx):
    raise LoiTool("Sai rồi, thử lại", ma="tham_so")


def _no_gia(args, ctx):
    raise ZeroDivisionError("chia cho 0")


def _cham_gia(args, ctx):
    for i in range(200):
        if ctx.dung.is_set():
            return loi("Đã dừng", "dung")
        ctx.tien_do("đang làm %d" % i)
        time.sleep(0.05)
    return ok("xong chậm")


def _dai_gia(args, ctx):
    return ok("x" * 20000)


def _ghi_file_gia(args, ctx):
    p = SafetyGia.duong_dan_an_toan(ctx.goc, args["duong_dan"])
    with open(p, "w", encoding="utf-8") as f:
        f.write(args["noi_dung"])
    DA_CHAY.append(("ghi_file", args, ctx.run_id))
    return ok("Đã ghi", files=[args["duong_dan"]])


def _ts(*bat_buoc, **them):
    props = {k: {"type": "string"} for k in bat_buoc}
    props.update({k: {"type": v} for k, v in them.items()})
    return {"type": "object", "properties": props, "required": list(bat_buoc)}


def tools_gia():
    return [
        ToolDef("ghi_gia", "Ghi file giả", _ts("ten"), NHOM_GHI, _ghi_gia),
        ToolDef("chay_gia", "Chạy lệnh giả", _ts("lenh"), NHOM_CHAY, _chay_gia),
        ToolDef("loi_gia", "Luôn LoiTool", _ts(), NHOM_DOC, _loi_gia),
        ToolDef("no_gia", "Luôn exception", _ts(), NHOM_DOC, _no_gia),
        ToolDef("cham_gia", "Tool chậm", _ts(), NHOM_DOC, _cham_gia),
        ToolDef("dai_gia", "Kết quả dài", _ts(), NHOM_DOC, _dai_gia),
        ToolDef("thieu_gia", "Cần thư viện không có", _ts(), NHOM_DOC, _chay_gia,
                thu_vien=["module_khong_ton_tai_xyz"]),
        ToolDef("ghi_file", "Ghi file chữ", _ts("duong_dan", "noi_dung"), NHOM_GHI, _ghi_file_gia),
        ToolDef("tao_docx", "Tạo Word giả (thiếu thư viện)", _ts("duong_dan"), NHOM_GHI, _ghi_file_gia,
                thu_vien=["module_khong_ton_tai_xyz"]),
    ]


# ---------------------------------------------------------------------------
class CoSo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ollama = OllamaGia()
        threading.Thread(target=cls.ollama.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.ollama.shutdown()
        cls.ollama.server_close()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_core_")
        self.cai_dat = {"model": "qwen-gia", "num_ctx": 4096, "agent_toi_da_buoc": 20, "agent_tu_duyet": []}
        self.log = []
        self.ollama.kich_ban = []
        self.ollama.yeu_cau = []
        self.ollama.capabilities = ["completion", "tools"]
        DA_CHAY.clear()
        SafetyGia.nhat_ky = []
        self._module_cu = core.MODULE_TOOL
        core.MODULE_TOOL = []
        core.khoi_tao(self.tmp, self.ollama.url, lambda: dict(self.cai_dat), lambda *a: self.log.append(a))
        core._safety = SafetyGia
        core.dang_ky_tool(tools_gia())

    def tearDown(self):
        core.dung_tat_ca()
        with core._khoa:
            core._runs.clear()
        core.MODULE_TOOL = self._module_cu
        shutil.rmtree(self.tmp, ignore_errors=True)

    # tiện ích
    def chay_het(self, run_id, timeout=15):
        """Đọc sự kiện cho tới ket_thuc, trả list sự kiện."""
        ds, tu, han = [], 0, time.time() + timeout
        while time.time() < han:
            moi, xong = core.su_kien(run_id, tu, 1.0)
            ds += moi
            if moi:
                tu = moi[-1]["seq"]
            if xong and any(s["loai"] == "ket_thuc" for s in ds):
                return ds
        self.fail("Run không kết thúc. Sự kiện: %s" % [s["loai"] for s in ds])

    def cho_loai(self, run_id, loai, timeout=10):
        tu, han = 0, time.time() + timeout
        while time.time() < han:
            moi, xong = core.su_kien(run_id, tu, 0.5)
            for s in moi:
                tu = s["seq"]
                if s["loai"] == loai:
                    return s
            if xong:
                break
        self.fail("Không thấy sự kiện " + loai)

    def loai(self, ds):
        return [s["loai"] for s in ds]

    def ket_thuc(self, ds):
        self.assertEqual(ds[-1]["loai"], "ket_thuc")
        return ds[-1]


# ---------------------------------------------------------------------------
class TestVongLap(CoSo):
    def test_ghi_roi_hoan_thanh(self):
        self.ollama.kich_ban = [goi("ghi_gia", {"ten": "a.txt"}),
                                goi("hoan_thanh", {"tom_tat": "Đã tạo a.txt", "files": ["a.txt", "bia.txt"]})]
        rid = core.bat_dau("Tạo file a.txt")
        ds = self.chay_het(rid)
        lo = self.loai(ds)
        self.assertEqual(lo[0], "bat_dau")
        for x in ("goi_tool", "da_duyet", "ket_qua_tool"):
            self.assertIn(x, lo)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "xong")
        self.assertEqual(kt["tom_tat"], "Đã tạo a.txt")
        self.assertEqual(kt["files"], ["a.txt"])  # bia.txt không có thật -> bị lọc
        self.assertEqual([s["seq"] for s in ds], list(range(1, len(ds) + 1)))
        dd = [s for s in ds if s["loai"] == "da_duyet"][0]
        self.assertEqual(dd["quyet_dinh"], "tu_duyet")
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "agent_ws", "a.txt")))

        # yêu cầu gửi Ollama
        b1, b2 = self.ollama.yeu_cau
        self.assertTrue(b1["stream"])
        self.assertIs(b1["think"], False)
        self.assertEqual(b1["options"]["temperature"], 0.2)
        self.assertGreaterEqual(b1["options"]["num_ctx"], 8192)
        ten_tools = [t["function"]["name"] for t in b1["tools"]]
        self.assertIn("ghi_gia", ten_tools)
        self.assertIn("hoan_thanh", ten_tools)
        self.assertIn("hoi_lai", ten_tools)
        self.assertNotIn("thieu_gia", ten_tools)  # thiếu thư viện -> không đưa cho model
        self.assertEqual(b1["messages"][0]["role"], "system")
        self.assertIn("hoan_thanh", b1["messages"][0]["content"])
        self.assertEqual(b1["messages"][1], {"role": "user", "content": "Tạo file a.txt"})
        tool_msg = b2["messages"][-1]
        self.assertEqual(tool_msg["role"], "tool")
        self.assertEqual(tool_msg["tool_name"], "ghi_gia")
        self.assertIn("Đã ghi a.txt", tool_msg["content"])
        self.assertNotIn("_tool", tool_msg)
        self.assertIn("tool_calls", b2["messages"][-2])

        # hồ sơ run
        hs = core.doc_run(rid)
        self.assertEqual(hs["trang_thai"], "xong")
        self.assertEqual(hs["files"], ["a.txt"])
        self.assertEqual(hs["buoc"][0]["ten"], "ghi_gia")
        self.assertEqual(hs["buoc"][0]["quyet_dinh"], "tu_duyet")
        self.assertTrue(hs["buoc"][0]["ok"])
        self.assertIsNotNone(hs["luc_ket_thuc"])
        p = os.path.join(self.tmp, "data", "agent", "runs", rid + ".json")
        with open(p, encoding="utf-8") as f:
            tren_dia = json.load(f)
        self.assertEqual(tren_dia["trang_thai"], "xong")
        self.assertEqual(tren_dia["su_kien"][-1]["loai"], "ket_thuc")
        # audit
        self.assertEqual(SafetyGia.nhat_ky[0][0], rid)
        self.assertEqual(SafetyGia.nhat_ky[0][1]["tool"], "ghi_gia")
        self.assertEqual(SafetyGia.nhat_ky[0][1]["quyet_dinh"], "tu_duyet")

    def test_khong_goi_tool_la_xong(self):
        self.ollama.kich_ban = [[{"content": "<think></think>Xin "}, {"content": "chào!"}]]
        rid = core.bat_dau("Chào")
        ds = self.chay_het(rid)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "xong")
        self.assertEqual(kt["tom_tat"], "Xin chào!")
        self.assertIn("Xin chào!", "".join(s["chu"] for s in ds if s["loai"] == "noi_dung").replace("<think></think>", ""))

    def test_gop_suy_nghi(self):
        manh = [{"thinking": "a%d " % i} for i in range(30)] + [{"content": "ok"}]
        self.ollama.kich_ban = [manh]
        rid = core.bat_dau("Nghĩ đi")
        ds = self.chay_het(rid)
        sn = [s for s in ds if s["loai"] == "suy_nghi"]
        self.assertTrue(sn)
        self.assertLess(len(sn), 30)
        self.assertEqual("".join(s["chu"] for s in sn), "".join(m["thinking"] for m in manh[:-1]))

    def test_arguments_la_chuoi_json(self):
        self.ollama.kich_ban = [[{"tool_calls": [{"function": {"name": "ghi_gia",
                                                               "arguments": json.dumps({"ten": "b.txt"})}}]}],
                                goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        self.assertEqual(DA_CHAY, [("ghi_gia", {"ten": "b.txt"})])
        self.assertEqual(self.ket_thuc(ds)["files"], ["b.txt"])

    def test_tool_la_va_thieu_tham_so(self):
        self.ollama.kich_ban = [goi("tool_bia", {"a": 1}), goi("ghi_gia", {}),
                                goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")
        b2 = self.ollama.yeu_cau[1]["messages"][-1]["content"]
        self.assertIn("Tool 'tool_bia' không tồn tại", b2)
        self.assertIn("ghi_gia", b2)
        b3 = self.ollama.yeu_cau[2]["messages"][-1]["content"]
        self.assertIn("Thiếu tham số bắt buộc: ten", b3)
        self.assertEqual(DA_CHAY, [])

    def test_tool_loi_va_exception(self):
        self.ollama.kich_ban = [goi("loi_gia", {}), goi("no_gia", {}), goi("thieu_gia", {}),
                                goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        kq = [s for s in ds if s["loai"] == "ket_qua_tool"]
        self.assertFalse(kq[0]["ok"])
        self.assertEqual(kq[0]["loi"], "Sai rồi, thử lại")
        self.assertEqual(kq[0]["ma"], "tham_so")
        self.assertFalse(kq[1]["ok"])
        self.assertIn("Lỗi nội bộ tool", kq[1]["loi"])
        self.assertEqual(kq[2]["ma"], "thieu_thu_vien")
        self.assertIn("LỖI: Sai rồi", self.ollama.yeu_cau[1]["messages"][-1]["content"])
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")

    def test_ket_qua_dai_bi_cat(self):
        self.ollama.kich_ban = [goi("dai_gia", {}), goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        kq = [s for s in ds if s["loai"] == "ket_qua_tool"][0]
        self.assertLessEqual(len(kq["ketqua"]), 1600)
        self.assertIn("lược", kq["ketqua"])
        noi_dung_model = self.ollama.yeu_cau[1]["messages"][-1]["content"]
        self.assertLessEqual(len(noi_dung_model), 6100)

    def test_het_buoc(self):
        self.ollama.kich_ban = [goi("ghi_gia", {"ten": "f%d.txt" % i}) for i in range(10)]
        rid = core.bat_dau("x", toi_da_buoc=3)
        ds = self.chay_het(rid)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "het_buoc")
        self.assertEqual(len(DA_CHAY), 3)
        self.assertEqual(core.doc_run(rid)["trang_thai"], "het_buoc")

    def test_chong_lap(self):
        self.ollama.kich_ban = [goi("ghi_gia", {"ten": "a.txt"}) for _ in range(10)]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "loi")
        self.assertIn("lặp lại", kt["tom_tat"])
        self.assertEqual(len(DA_CHAY), 4)  # lần thứ 5 không chạy
        lan4 = self.ollama.yeu_cau[3]["messages"]
        self.assertEqual(lan4[-1]["role"], "system")
        self.assertIn("Bạn đang lặp lại", lan4[-1]["content"])
        self.assertNotIn("Bạn đang lặp lại", json.dumps(self.ollama.yeu_cau[2]["messages"], ensure_ascii=False))

    def test_giao_thuc_du_phong(self):
        self.ollama.capabilities = ["completion"]
        self.ollama.kich_ban = [
            chu('Tôi sẽ ghi file.\n<tool_call>{"name": "ghi_gia", "arguments": {"ten": "c.txt"}}</tool_call>'),
            chu('<tool_call>\n{"name": "hoan_thanh", "arguments": {"tom_tat": "Xong c"}}\n</tool_call>'),
        ]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "xong")
        self.assertEqual(kt["tom_tat"], "Xong c")
        self.assertEqual(DA_CHAY, [("ghi_gia", {"ten": "c.txt"})])
        b1, b2 = self.ollama.yeu_cau
        self.assertNotIn("tools", b1)
        self.assertIn("<tool_call>", b1["messages"][0]["content"])
        self.assertIn("ghi_gia(ten:string)", b1["messages"][0]["content"])
        self.assertEqual(b2["messages"][-1]["role"], "user")
        self.assertIn("[Kết quả tool ghi_gia]", b2["messages"][-1]["content"])

    def test_du_phong_json_sai(self):
        self.ollama.capabilities = ["completion"]
        self.ollama.kich_ban = [chu("<tool_call>{name: sai}</tool_call>"),
                                chu('<tool_call>{"name":"hoan_thanh","arguments":{"tom_tat":"ok"}}</tool_call>')]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")
        self.assertIn("Không đọc được", self.ollama.yeu_cau[1]["messages"][-1]["content"])

    def test_ollama_loi_http(self):
        self.ollama.kich_ban = [{"http": 404, "error": "model 'qwen-gia' not found"}]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        self.assertIn("loi", self.loai(ds))
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "loi")
        self.assertIn("not found", kt["tom_tat"])
        self.assertEqual(len(self.ollama.yeu_cau), 1)  # lỗi HTTP không thử lại

    def test_ollama_sap_thu_lai(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cong = s.getsockname()[1]
        s.close()
        core._ollama = "http://127.0.0.1:%d" % cong
        t0 = time.time()
        rid = core.bat_dau("x")
        ds = self.chay_het(rid, timeout=40)
        kt = self.ket_thuc(ds)
        self.assertEqual(kt["ly_do"], "loi")
        self.assertIn("Không kết nối được Ollama", kt["tom_tat"])
        self.assertGreaterEqual(time.time() - t0, 2.0)  # có chờ 2 giây rồi thử lại


class TestDuyet(CoSo):
    def test_dong_y(self):
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"}), goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        cd = self.cho_loai(rid, "cho_duyet")
        self.assertEqual(cd["ten"], "chay_gia")
        self.assertEqual(cd["tham_so"], {"lenh": "dir"})
        self.assertIn("dir", cd["ly_do"])
        self.assertEqual(core.doc_run(rid)["trang_thai"], "cho_duyet")
        self.assertEqual([r["trang_thai"] for r in core.ds_run() if r["run_id"] == rid], ["cho_duyet"])
        self.assertEqual(DA_CHAY, [])
        with self.assertRaises(ValueError):
            core.duyet(rid, cd["buoc"] + 1, "dong_y")
        with self.assertRaises(ValueError):
            core.duyet(rid, cd["buoc"], "co_le")
        with self.assertRaises(ValueError):
            core.tra_loi(rid, "abc")
        core.duyet(rid, cd["buoc"], "dong_y")
        ds = self.chay_het(rid)
        self.assertEqual([s["quyet_dinh"] for s in ds if s["loai"] == "da_duyet"], ["dong_y"])
        self.assertEqual(DA_CHAY, [("chay_gia", {"lenh": "dir"})])
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")
        self.assertEqual(SafetyGia.nhat_ky[-1][1]["quyet_dinh"], "nguoi_duyet")
        self.assertEqual(core.doc_run(rid)["buoc"][0]["quyet_dinh"], "dong_y")

    def test_tu_choi(self):
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "del x"}), goi("hoan_thanh", {"tom_tat": "thôi"})]
        rid = core.bat_dau("x")
        cd = self.cho_loai(rid, "cho_duyet")
        core.duyet(rid, cd["buoc"], "tu_choi", "nguy hiểm")
        ds = self.chay_het(rid)
        self.assertEqual(DA_CHAY, [])
        msg = self.ollama.yeu_cau[1]["messages"][-1]["content"]
        self.assertIn("từ chối", msg)
        self.assertIn("nguy hiểm", msg)
        self.assertEqual(SafetyGia.nhat_ky[-1][1]["quyet_dinh"], "tu_choi")
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")

    def test_tu_duyet_theo_cai_dat(self):
        self.cai_dat["agent_tu_duyet"] = ["chay"]
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"}), goi("hoan_thanh", {"tom_tat": "ok"})]
        ds = self.chay_het(core.bat_dau("x"))
        self.assertNotIn("cho_duyet", self.loai(ds))
        self.assertEqual(len(DA_CHAY), 1)

    def test_cam(self):
        self.cai_dat["agent_tu_duyet"] = ["chay"]
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "cam format c:"}), goi("hoan_thanh", {"tom_tat": "ok"})]
        ds = self.chay_het(core.bat_dau("x"))
        self.assertEqual([s["quyet_dinh"] for s in ds if s["loai"] == "da_duyet"], ["cam"])
        self.assertEqual(DA_CHAY, [])
        kq = [s for s in ds if s["loai"] == "ket_qua_tool"][0]
        self.assertEqual(kq["ma"], "bi_cam")
        self.assertEqual(SafetyGia.nhat_ky[-1][1]["quyet_dinh"], "cam")

    def test_hoi_lai(self):
        self.ollama.kich_ban = [goi("hoi_lai", {"cau_hoi": "Tên file là gì?"}),
                                goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        s = self.cho_loai(rid, "cho_tra_loi")
        self.assertEqual(s["cau_hoi"], "Tên file là gì?")
        self.assertEqual(core.doc_run(rid)["trang_thai"], "cho_tra_loi")
        with self.assertRaises(ValueError):
            core.duyet(rid, 1, "dong_y")
        core.tra_loi(rid, "bao_cao.docx")
        ds = self.chay_het(rid)
        self.assertIn("bao_cao.docx", self.ollama.yeu_cau[1]["messages"][-1]["content"])
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "xong")

    def test_dung_khi_cho_duyet(self):
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"})]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "cho_duyet")
        core.dung(rid)
        ds = self.chay_het(rid, timeout=5)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "dung")
        self.assertEqual(DA_CHAY, [])
        self.assertEqual(core.doc_run(rid)["trang_thai"], "dung")

    def test_dung_khi_cho_tra_loi(self):
        self.ollama.kich_ban = [goi("hoi_lai", {"cau_hoi": "?"})]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "cho_tra_loi")
        core.dung(rid)
        self.assertEqual(self.ket_thuc(self.chay_het(rid, timeout=5))["ly_do"], "dung")

    def test_dung_tool_cham(self):
        self.ollama.kich_ban = [goi("cham_gia", {})]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "tien_do")
        t0 = time.time()
        core.dung(rid)
        ds = self.chay_het(rid, timeout=5)
        self.assertLess(time.time() - t0, 3)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "dung")
        self.assertTrue(all(s["buoc"] == 1 for s in ds if s["loai"] == "tien_do"))

    def test_dung_khi_model_dang_sinh(self):
        self.ollama.kich_ban = [[{"content": "a"}, {"_ngu": 5}, {"content": "b"}]]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "noi_dung")
        t0 = time.time()
        core.dung(rid)
        ds = self.chay_het(rid, timeout=5)
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(self.ket_thuc(ds)["ly_do"], "dung")

    def test_dung_tat_ca(self):
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"})]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "cho_duyet")
        core.dung_tat_ca()
        self.assertEqual(core.doc_run(rid)["trang_thai"], "dung")
        core.dung_tat_ca()  # gọi lại không lỗi


class TestApi(CoSo):
    def test_tham_so_sai_va_mot_run(self):
        with self.assertRaises(ValueError):
            core.bat_dau("   ")
        with self.assertRaises(ValueError):
            core.bat_dau("x", thu_muc=os.path.join(self.tmp, "khong_co"))
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"})]
        rid = core.bat_dau("x")
        self.cho_loai(rid, "cho_duyet")
        with self.assertRaises(RuntimeError):
            core.bat_dau("y")
        core.dung(rid)
        self.chay_het(rid)
        self.ollama.kich_ban = [chu("xong")]
        rid2 = core.bat_dau("y")  # run trước đã xong -> chạy được
        self.chay_het(rid2)

    def test_mac_dinh_tu_cai_dat(self):
        self.cai_dat.update({"agent_model": "model-agent", "agent_toi_da_buoc": 500})
        ws = os.path.join(self.tmp, "ws_rieng")
        os.makedirs(ws)
        self.cai_dat["agent_thu_muc"] = ws
        self.ollama.kich_ban = [chu("ok")]
        rid = core.bat_dau("x")
        ds = self.chay_het(rid)
        bd = ds[0]
        self.assertEqual(bd["model"], "model-agent")
        self.assertEqual(os.path.normcase(bd["goc"]), os.path.normcase(os.path.realpath(ws)))
        self.assertEqual(core.doc_run(rid)["toi_da_buoc"], 100)
        self.assertEqual(self.ollama.yeu_cau[0]["model"], "model-agent")
        self.ollama.kich_ban = [chu("ok")]
        rid = core.bat_dau("x", model="m2", toi_da_buoc=5)
        self.chay_het(rid)
        self.assertEqual(self.ollama.yeu_cau[-1]["model"], "m2")
        self.assertEqual(core.doc_run(rid)["toi_da_buoc"], 5)

    def test_khong_ton_tai(self):
        for ham, args in ((core.su_kien, ("khongco",)), (core.doc_run, ("khongco",)),
                          (core.dung, ("khongco",)), (core.duyet, ("khongco", 1, "dong_y")),
                          (core.tra_loi, ("khongco", "a")), (core.duong_dan_file, ("khongco", "a")),
                          (core.doc_run, ("../../etc",))):
            with self.assertRaises(KeyError, msg=ham.__name__):
                ham(*args)

    def test_su_kien_long_poll(self):
        self.ollama.kich_ban = [goi("chay_gia", {"lenh": "dir"})]
        rid = core.bat_dau("x")
        cd = self.cho_loai(rid, "cho_duyet")
        ds, xong = core.su_kien(rid, 0, 0)
        self.assertFalse(xong)
        tu = ds[-1]["seq"]
        t0 = time.time()
        ds, xong = core.su_kien(rid, tu, 0.4)
        self.assertEqual(ds, [])
        self.assertGreaterEqual(time.time() - t0, 0.35)
        # sự kiện mới đánh thức long-poll ngay
        threading.Timer(0.2, core.duyet, args=(rid, cd["buoc"], "dong_y")).start()
        t0 = time.time()
        ds, xong = core.su_kien(rid, tu, 10)
        self.assertLess(time.time() - t0, 3)
        self.assertTrue(ds)
        self.chay_het(rid)
        # run xong: trả ngay, xong=True
        t0 = time.time()
        ds, xong = core.su_kien(rid, 10 ** 6, 10)
        self.assertTrue(xong)
        self.assertEqual(ds, [])
        self.assertLess(time.time() - t0, 1)

    def test_ds_run_va_doc_tu_dia(self):
        self.ollama.kich_ban = [chu("một")]
        r1 = core.bat_dau("Mục tiêu 1")
        self.chay_het(r1)
        time.sleep(0.02)
        self.ollama.kich_ban = [chu("hai")]
        r2 = core.bat_dau("Mục tiêu 2")
        self.chay_het(r2)
        ds = core.ds_run()
        self.assertEqual([r["run_id"] for r in ds][:2], [r2, r1])
        self.assertEqual(set(ds[0]), {"run_id", "muc_tieu", "luc", "trang_thai", "model"})
        # xóa khỏi bộ nhớ -> đọc từ đĩa
        with core._khoa:
            core._runs.clear()
        hs = core.doc_run(r1)
        self.assertEqual(hs["muc_tieu"], "Mục tiêu 1")
        self.assertEqual(hs["tom_tat"], "một")
        ds_sk, xong = core.su_kien(r1, 0)
        self.assertTrue(xong)
        self.assertEqual(ds_sk[-1]["loai"], "ket_thuc")
        self.assertEqual([r["run_id"] for r in core.ds_run()][:2], [r2, r1])
        with self.assertRaises(ValueError):
            core.duyet(r1, 1, "dong_y")
        core.dung(r1)  # đã xong: không lỗi

    def test_khoi_dong_lai_danh_dau_loi(self):
        p = os.path.join(self.tmp, "data", "agent", "runs", "cu1234.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"run_id": "cu1234", "muc_tieu": "cũ", "model": "m", "goc": self.tmp,
                       "luc_bat_dau": 1.0, "trang_thai": "cho_duyet", "files": [],
                       "buoc": [], "su_kien": [{"seq": 1, "luc": 1.0, "loai": "bat_dau"}]}, f)
        core.khoi_tao(self.tmp, self.ollama.url, lambda: dict(self.cai_dat), lambda *a: None)
        core._safety = SafetyGia
        hs = core.doc_run("cu1234")
        self.assertEqual(hs["trang_thai"], "loi")
        self.assertEqual(hs["tom_tat"], "App tắt giữa chừng")
        self.assertEqual(hs["su_kien"][-1]["loai"], "ket_thuc")
        self.assertEqual(hs["su_kien"][-1]["seq"], 2)

    def test_duong_dan_file(self):
        self.ollama.kich_ban = [goi("ghi_gia", {"ten": "kq.txt"}), goi("hoan_thanh", {"tom_tat": "ok"})]
        rid = core.bat_dau("x")
        self.chay_het(rid)
        ws = os.path.realpath(os.path.join(self.tmp, "data", "agent_ws"))
        self.assertEqual(core.duong_dan_file(rid, "kq.txt"), os.path.join(ws, "kq.txt"))
        self.assertEqual(core.duong_dan_file(rid, ""), ws)
        self.assertEqual(core.duong_dan_file("chat", "kq.txt"), os.path.join(ws, "kq.txt"))
        with self.assertRaises(LoiTool) as cm:
            core.duong_dan_file(rid, "../../ngoai.txt")
        self.assertEqual(cm.exception.ma, "bi_cam")

    def test_ds_tool(self):
        ds = {t["ten"]: t for t in core.ds_tool()}
        self.assertTrue(ds["ghi_gia"]["san_sang"])
        self.assertEqual(ds["ghi_gia"]["thieu"], [])
        self.assertFalse(ds["thieu_gia"]["san_sang"])
        self.assertEqual(ds["thieu_gia"]["thieu"], ["module_khong_ton_tai_xyz"])
        self.assertIn("hoan_thanh", ds)
        self.assertIn("hoi_lai", ds)
        self.assertEqual(set(ds["ghi_gia"]), {"ten", "mo_ta", "nhom", "tham_so", "san_sang", "thieu"})

    def test_dang_ky_tool_bo_qua_sai(self):
        so = core.dang_ky_tool([
            ToolDef("ghi_gia", "trùng", _ts(), NHOM_DOC, _chay_gia),
            ToolDef("Ten Sai", "x", _ts(), NHOM_DOC, _chay_gia),
            ToolDef("nhom_sai", "x", _ts(), "khong_co", _chay_gia),
            ToolDef("hoan_thanh", "trùng tích hợp", _ts(), NHOM_DOC, _chay_gia),
            "khong_phai_tooldef",
            ToolDef("tool_moi", "x", _ts(), NHOM_DOC, _chay_gia),
        ])
        self.assertEqual(so, 1)
        self.assertIn("tool_moi", [t["ten"] for t in core.ds_tool()])

    def test_khoi_tao_module_loi_khong_anh_huong(self):
        tot = types.ModuleType("agent.tools_gia_tot")
        tot.lay_tools = lambda: [ToolDef("tool_tot", "tốt", _ts(), NHOM_DOC, _chay_gia)]
        hong = types.ModuleType("agent.tools_gia_hong")

        def _hong():
            raise RuntimeError("module hỏng")
        hong.lay_tools = _hong
        sys.modules["agent.tools_gia_tot"] = tot
        sys.modules["agent.tools_gia_hong"] = hong
        try:
            core.MODULE_TOOL = ["tools_gia_hong", "tools_khong_ton_tai_abc", "tools_gia_tot"]
            log = []
            core.khoi_tao(self.tmp, self.ollama.url, lambda: dict(self.cai_dat), lambda *a: log.append(a))
            ten = [t["ten"] for t in core.ds_tool()]
            self.assertIn("tool_tot", ten)
            noi = " ".join(str(x) for dong in log for x in dong)
            self.assertIn("tools_gia_hong", noi)
            self.assertIn("tools_khong_ton_tai_abc", noi)
            for p in ("data/agent/runs", "data/agent/tmp", "data/agent_ws"):
                self.assertTrue(os.path.isdir(os.path.join(self.tmp, p)), p)
        finally:
            sys.modules.pop("agent.tools_gia_tot", None)
            sys.modules.pop("agent.tools_gia_hong", None)


class TestChat(CoSo):
    def test_ds_tool_chat(self):
        ds = core.ds_tool_chat()
        ten = [t["function"]["name"] for t in ds]
        self.assertIn("ghi_file", ten)
        self.assertIn("giao_agent", ten)
        self.assertNotIn("tao_docx", ten)   # thiếu thư viện
        self.assertNotIn("chay_gia", ten)   # không thuộc CHAT_TOOLS
        self.assertNotIn("ghi_gia", ten)
        for t in ds:
            self.assertEqual(t["type"], "function")
            self.assertIn("parameters", t["function"])
        ga = [t for t in ds if t["function"]["name"] == "giao_agent"][0]
        self.assertEqual(ga["function"]["parameters"]["required"], ["muc_tieu"])

    def test_chay_tool_don(self):
        kq = core.chay_tool_don("ghi_file", {"duong_dan": "don.txt", "noi_dung": "Xin chào"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["don.txt"])
        with open(os.path.join(self.tmp, "data", "agent_ws", "don.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "Xin chào")
        self.assertEqual(DA_CHAY[-1][2], "chat")
        self.assertEqual(SafetyGia.nhat_ky[-1][0], "chat")
        self.assertEqual(SafetyGia.nhat_ky[-1][1]["tool"], "ghi_file")
        # thư mục riêng
        rieng = os.path.join(self.tmp, "rieng")
        os.makedirs(rieng)
        kq = core.chay_tool_don("ghi_file", '{"duong_dan": "r.txt", "noi_dung": "a"}', thu_muc=rieng)
        self.assertTrue(kq["ok"])
        self.assertTrue(os.path.isfile(os.path.join(rieng, "r.txt")))

    def test_chay_tool_don_loi(self):
        with self.assertRaises(KeyError):
            core.chay_tool_don("chay_gia", {"lenh": "dir"})
        with self.assertRaises(KeyError):
            core.chay_tool_don("giao_agent", {"muc_tieu": "x"})
        self.assertEqual(core.chay_tool_don("tao_docx", {"duong_dan": "a.docx"})["ma"], "thieu_thu_vien")
        self.assertEqual(core.chay_tool_don("doc_pdf", {})["ma"], "khong_tim_thay")  # chưa đăng ký
        self.assertEqual(core.chay_tool_don("ghi_file", {"duong_dan": "a"})["ma"], "tham_so")
        self.assertEqual(core.chay_tool_don("ghi_file", "{sai")["ma"], "tham_so")
        kq = core.chay_tool_don("ghi_file", {"duong_dan": "cam.txt", "noi_dung": "cam"})
        self.assertEqual(kq["ma"], "bi_cam")
        self.assertFalse(kq["ok"])
        kq = core.chay_tool_don("ghi_file", {"duong_dan": "../ngoai.txt", "noi_dung": "a"})
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["ma"], "bi_cam")  # tool raise LoiTool từ safety
        kq = core.chay_tool_don("ghi_file", {"duong_dan": "a", "noi_dung": "a"}, thu_muc=os.path.join(self.tmp, "kc"))
        self.assertFalse(kq["ok"])

    def test_ds_tool_chat_gon(self):
        """Mục 13.2: gon=True chỉ có 3 tool markdown + giao_agent; gon=False như cũ + 3 tool markdown."""
        self.assertEqual(core.CHAT_TOOLS_GON, ["markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf"])
        self.assertTrue(set(core.CHAT_TOOLS_GON) <= set(core.CHAT_TOOLS))
        cu = [t["function"]["name"] for t in core.ds_tool_chat()]
        self.assertEqual(cu, ["ghi_file", "giao_agent"])   # chưa có tool markdown -> y như cũ
        self.assertEqual([t["function"]["name"] for t in core.ds_tool_chat(gon=True)], ["giao_agent"])
        so = core.dang_ky_tool([ToolDef(t, "Markdown giả", _ts("markdown"), NHOM_GHI,
                                        lambda a, c: ok("Đã tạo a.docx", files=["a.docx"]))
                                for t in core.CHAT_TOOLS_GON])
        self.assertEqual(so, 3)
        gon = core.ds_tool_chat(gon=True)
        self.assertEqual([t["function"]["name"] for t in gon], core.CHAT_TOOLS_GON + ["giao_agent"])
        self.assertIn("Ví dụ", gon[-1]["function"]["description"])
        self.assertEqual(gon[-1]["function"]["parameters"]["required"], ["muc_tieu"])
        du = [t["function"]["name"] for t in core.ds_tool_chat(gon=False)]
        self.assertEqual(du, ["ghi_file"] + core.CHAT_TOOLS_GON + ["giao_agent"])
        self.assertEqual(core.ds_tool_chat(), core.ds_tool_chat(gon=False))
        self.assertEqual(core.ds_tool_chat()[-1], core.SCHEMA_GIAO_AGENT)
        # chay_tool_don nhận tool markdown (không KeyError), vẫn kiểm tham số bắt buộc
        self.assertTrue(core.chay_tool_don("markdown_sang_docx", {"markdown": "# Xin chào"})["ok"])
        self.assertEqual(core.chay_tool_don("markdown_sang_pdf", {})["ma"], "tham_so")

    def test_tools_markdown_that(self):
        """Nạp agent/tools_markdown.py thật qua MODULE_TOOL và tạo file Word từ chat."""
        self.assertIn("tools_markdown", self._module_cu)
        core.MODULE_TOOL = ["tools_markdown"]
        core.khoi_tao(self.tmp, self.ollama.url, lambda: dict(self.cai_dat), lambda *a: self.log.append(a))
        core._safety = SafetyGia
        ten = [t["ten"] for t in core.ds_tool()]
        for t in core.CHAT_TOOLS_GON:
            self.assertIn(t, ten)
        if not core._co_module("docx"):
            self.skipTest("thiếu python-docx")
        kq = core.chay_tool_don("markdown_sang_docx", {"markdown": "# Đơn xin nghỉ phép\n\n- Họ tên: Ánh",
                                                       "duong_dan": "don.docx"})
        self.assertTrue(kq["ok"], kq)
        self.assertEqual(kq["files"], ["don.docx"])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "agent_ws", "don.docx")))
        self.assertIn("markdown_sang_docx", [t["function"]["name"] for t in core.ds_tool_chat(gon=True)])

    def test_chay_tool_don_can_duyet_tra_loi(self):
        class SafetyKhat(SafetyGia):
            @staticmethod
            def kiem_tra(tool, args, ctx):
                return {"hanh_dong": "can_duyet", "ly_do": "ghi ra ngoài"}
        core._safety = SafetyKhat
        kq = core.chay_tool_don("ghi_file", {"duong_dan": "x.txt", "noi_dung": "a"})
        self.assertEqual(kq["ma"], "can_duyet")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data", "agent_ws", "x.txt")))


class TestTienIch(unittest.TestCase):
    def test_thu_gon_ngu_canh(self):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
        for i in range(8):
            msgs.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "t"}}]})
            msgs.append({"role": "tool", "tool_name": "t", "content": ("%d" % i) * 4000, "_tool": True})
        self.assertFalse(core._thu_gon([dict(m) for m in msgs[:4]], 8192))
        self.assertTrue(core._thu_gon(msgs, 8192))
        tool = [m for m in msgs if m.get("_tool")]
        self.assertTrue(all(m["content"] == core.CHU_DA_LUOC for m in tool[:4]))
        self.assertTrue(all(m["content"] != core.CHU_DA_LUOC for m in tool[4:]))
        self.assertEqual(msgs[0]["content"], "s")

    def test_tach_tool_call(self):
        kq = core._tach_tool_call('a <tool_call>```json\n{"name":"x","arguments":{"a":1}}\n```</tool_call> b'
                                  '<tool_call>{"name":"y","parameters":{"b":2}}')
        self.assertEqual(kq, [{"function": {"name": "x", "arguments": {"a": 1}}},
                              {"function": {"name": "y", "arguments": {"b": 2}}}])
        self.assertEqual(core._tach_tool_call("không có gì"), [])

    def test_rut_gon(self):
        s = "a" * 3000 + "b" * 3000
        r = core._rut_gon(s, 1500)
        self.assertLessEqual(len(r), 1500)
        self.assertTrue(r.startswith("a") and r.endswith("b"))
        self.assertIn("lược", r)
        self.assertEqual(core._rut_gon("ngắn", 10), "ngắn")

    def test_safety_du_phong(self):
        sd = core._SafetyDuPhong
        goc = tempfile.mkdtemp()
        try:
            self.assertTrue(sd.duong_dan_an_toan(goc, "a.txt").endswith("a.txt"))
            for xau in ("../a.txt", "C:\\Windows\\x", "\\\\may\\chia\\a", ".git/config"):
                with self.assertRaises(LoiTool, msg=xau):
                    sd.duong_dan_an_toan(goc, xau)
            from agent.kieu import Ctx
            ctx = Ctx("r", goc, threading.Event(), cai_dat={"agent_tu_duyet": ["chay"]})
            t_chay = ToolDef("c", "c", _ts(), NHOM_CHAY, _chay_gia)
            t_ghi = ToolDef("g", "g", _ts(), NHOM_GHI, _chay_gia)
            self.assertEqual(sd.kiem_tra(t_chay, {"lenh": "dir"}, ctx)["hanh_dong"], "can_duyet")
            self.assertEqual(sd.kiem_tra(t_ghi, {"duong_dan": "a.txt"}, ctx)["hanh_dong"], "cho_phep")
            self.assertEqual(sd.kiem_tra(t_ghi, {"duong_dan": "../a.txt"}, ctx)["hanh_dong"], "can_duyet")
        finally:
            shutil.rmtree(goc, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
