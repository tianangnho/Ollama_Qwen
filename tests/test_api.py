# -*- coding: utf-8 -*-
"""
Kiểm thử agent/api.py + các chỗ sửa trong app.py (T6).

Khởi động MayChu thật của app.py trên cổng 0 với một core giả (cùng API mục 6.1/12.1) và deps giả,
gọi từng route /api/agent/... bằng http.client. Không đụng data/ (cài đặt, log đều trỏ vào thư mục tạm).

Chạy:  python -m unittest discover tests -v      (từ thư mục gốc của app)
"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

GOC_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if GOC_APP not in sys.path:
    sys.path.insert(0, GOC_APP)

import app  # noqa: E402
from agent import api  # noqa: E402
from agent.kieu import LoiTool, loi, ok  # noqa: E402

CHAT_TOOLS = ["tao_docx", "doc_docx", "tao_xlsx", "doc_xlsx", "sua_xlsx", "tao_pdf", "doc_pdf",
              "ghi_file", "doc_file", "liet_ke_thu_muc",
              "markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf"]
CHAT_TOOLS_GON = ["markdown_sang_docx", "markdown_sang_xlsx", "markdown_sang_pdf"]


# ---------------------------------------------------------------------------
# Core giả: cùng API với agent/core.py (mục 6.1 + 12.1)
# ---------------------------------------------------------------------------
class CoreGia:
    def __init__(self, goc_run, goc_chat):
        self.goc_run = goc_run
        self.goc_chat = goc_chat
        self.cv = threading.Condition()
        self.runs = {}
        self.lan_goi_su_kien = []     # thời điểm mỗi lần su_kien được gọi
        self.da_duyet = []
        self.da_tra_loi = []
        self.kiem_duong_dan = True    # False = core "ngây thơ", không kiểm đường dẫn -> api phải tự chặn
        self.hieu_chat = False        # False = duong_dan_file("chat") ném KeyError (api tự tính thư mục)
        self.loi_bat_ngo = False
        self.lan_bat_dau = []
        self.lan_chay_tool = []

    # --- 6.1 ---
    def ds_tool(self):
        if self.loi_bat_ngo:
            raise ZeroDivisionError("lỗi bất ngờ trong core")
        return [{"ten": "tao_docx", "mo_ta": "Tạo Word", "nhom": "ghi", "tham_so": {}, "san_sang": False,
                 "thieu": ["docx"]},
                {"ten": "chay_lenh", "mo_ta": "Chạy lệnh", "nhom": "chay", "tham_so": {}, "san_sang": True,
                 "thieu": []}]

    def bat_dau(self, muc_tieu, *, model="", thu_muc="", toi_da_buoc=0):
        if not muc_tieu.strip():
            raise ValueError("Mục tiêu rỗng")
        with self.cv:
            if any(not r["xong"] for r in self.runs.values()):
                raise RuntimeError("Đang có run khác chạy")
            run_id = "r%d" % (len(self.runs) + 1)
            self.lan_bat_dau.append(dict(muc_tieu=muc_tieu, model=model, thu_muc=thu_muc, toi_da_buoc=toi_da_buoc))
            self.runs[run_id] = {"run_id": run_id, "muc_tieu": muc_tieu, "model": model or "qwen3:4b",
                                 "goc": self.goc_run, "luc_bat_dau": time.time(), "trang_thai": "dang_chay",
                                 "buoc": [], "su_kien": [], "xong": False, "cho_buoc": 1}
            self._them(run_id, "bat_dau", muc_tieu=muc_tieu)
            return run_id

    def _them(self, run_id, loai, **them):
        with self.cv:
            r = self.runs[run_id]
            sk = {"seq": len(r["su_kien"]) + 1, "luc": time.time(), "loai": loai}
            sk.update(them)
            r["su_kien"].append(sk)
            if loai == "ket_thuc":
                r["xong"] = True
                r["trang_thai"] = them.get("ly_do", "xong")
            self.cv.notify_all()

    def su_kien(self, run_id, tu_seq=0, cho_giay=25.0):
        self.lan_goi_su_kien.append(time.monotonic())
        het = time.monotonic() + cho_giay
        with self.cv:
            if run_id not in self.runs:
                raise KeyError("Không có run " + run_id)
            while True:
                r = self.runs[run_id]
                moi = [s for s in r["su_kien"] if s["seq"] > tu_seq]
                if moi or r["xong"]:
                    return moi, r["xong"]
                con = het - time.monotonic()
                if con <= 0:
                    return [], False
                self.cv.wait(con)

    def duyet(self, run_id, buoc, quyet_dinh, ghi_chu=""):
        r = self.runs[run_id]
        if buoc != r["cho_buoc"]:
            raise ValueError("Bước %s không chờ duyệt" % buoc)
        self.da_duyet.append((run_id, buoc, quyet_dinh, ghi_chu))

    def tra_loi(self, run_id, cau_tra_loi):
        self.runs[run_id]
        self.da_tra_loi.append((run_id, cau_tra_loi))

    def dung(self, run_id):
        if run_id not in self.runs:
            raise KeyError(run_id)
        self._them(run_id, "ket_thuc", ly_do="dung", tom_tat="", files=[])

    def ds_run(self):
        return [{"run_id": r["run_id"], "muc_tieu": r["muc_tieu"], "luc": r["luc_bat_dau"],
                 "trang_thai": r["trang_thai"], "model": r["model"]} for r in reversed(list(self.runs.values()))]

    def doc_run(self, run_id):
        r = self.runs[run_id]
        return {k: v for k, v in r.items() if k not in ("xong", "cho_buoc")}

    def duong_dan_file(self, run_id, p):
        if run_id == "chat":
            if not self.hieu_chat:
                raise KeyError("chat")
            goc = self.goc_chat
        else:
            goc = self.runs[run_id]["goc"]
        that = os.path.realpath(os.path.join(goc, p))
        if self.kiem_duong_dan:
            g = os.path.realpath(goc)
            if os.path.commonpath([g, that]) != g:
                raise LoiTool("Đường dẫn ra ngoài thư mục làm việc", ma="bi_cam")
        return that

    # --- 12.1 ---
    def ds_tool_chat(self, gon=False):
        self.lan_ds_tool_chat = getattr(self, "lan_ds_tool_chat", []) + [gon]
        return [{"type": "function", "function": {"name": t, "description": t, "parameters": {}}}
                for t in (CHAT_TOOLS_GON if gon else CHAT_TOOLS[:2])] + \
            [{"type": "function", "function": {"name": "giao_agent"}}]

    def chay_tool_don(self, ten, tham_so, *, thu_muc=""):
        if ten not in CHAT_TOOLS:
            raise KeyError(ten)
        self.lan_chay_tool.append((ten, tham_so, thu_muc))
        if ten in ("tao_docx", "markdown_sang_docx"):
            p = tham_so.get("duong_dan") or "a.docx"
            os.makedirs(self.goc_chat, exist_ok=True)
            with open(os.path.join(self.goc_chat, p), "wb") as f:
                f.write(b"PK-gia-docx")
            return ok("Đã tạo " + p, files=[p])
        return loi("Thiếu thư viện python-docx", ma="thieu_thu_vien")


class DepsGia:
    GOI = [("python-docx", "docx", "Word"), ("openpyxl", "openpyxl", "Excel"),
           ("reportlab", "reportlab", "PDF"), ("pypdf", "pypdf", "Đọc PDF")]

    def __init__(self):
        self.lan_cai = []

    def trang_thai(self):
        return [{"goi": g, "module": m, "da_cai": False, "phien_ban": None, "dung_cho": d} for g, m, d in self.GOI]

    def cai(self, goi, ghi_dong):
        self.lan_cai.append(goi)
        ghi_dong("Collecting python-docx")
        ghi_dong("Successfully installed python-docx-1.1.0 (đã cài)\n")
        return True


# ---------------------------------------------------------------------------
class TestApiAgent(unittest.TestCase):
    def setUp(self):
        self.tam = tempfile.mkdtemp(prefix="test_api_")
        self.ws = os.path.join(self.tam, "ws")
        self.ws_chat = os.path.join(self.tam, "ws_chat")
        os.makedirs(os.path.join(self.ws, "sub"))
        os.makedirs(os.path.join(self.ws, ".git"))
        with open(os.path.join(self.ws, ".git", "config"), "w") as f:
            f.write("bi mat")
        with open(os.path.join(self.tam, "ngoai.txt"), "w") as f:
            f.write("file ngoai thu muc lam viec")
        self.ten_viet = "Báo cáo đơn xin nghỉ #1.docx"
        with open(os.path.join(self.ws, self.ten_viet), "wb") as f:
            f.write(b"noi-dung-docx")

        self.core = CoreGia(self.ws, self.ws_chat)
        self.deps = DepsGia()
        self.cai_dat = {"agent_thu_muc": self.ws_chat, "chat_dung_agent": True}
        self.da_mo = []
        self.vas = [
            mock.patch.object(api, "core", self.core),
            mock.patch.object(api, "deps", self.deps),
            mock.patch.object(api, "_mo", lambda p: self.da_mo.append(p)),
            mock.patch.object(app, "doc_cai_dat", lambda: dict(self.cai_dat)),
            mock.patch.object(app, "ghi_log", lambda *a: None),
            mock.patch.object(app, "FILE_LOG", os.path.join(self.tam, "app.log")),
        ]
        for v in self.vas:
            v.start()
        self.may_chu = app.MayChu(("127.0.0.1", 0), app.XuLy)
        self.cong = self.may_chu.server_address[1]
        self.luong = threading.Thread(target=self.may_chu.serve_forever, kwargs={"poll_interval": 0.05},
                                      daemon=True)
        self.luong.start()

    def tearDown(self):
        self.may_chu.shutdown()
        self.may_chu.server_close()
        for v in reversed(self.vas):
            v.stop()
        shutil.rmtree(self.tam, ignore_errors=True)

    # ---- tiện ích ----
    def goi(self, pt, duong_dan, body=None, headers=None, raw=None, timeout=30):
        c = http.client.HTTPConnection("127.0.0.1", self.cong, timeout=timeout)
        h = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(pt, duong_dan, body=data, headers=h)
        r = c.getresponse()
        noi_dung = r.read()
        c.close()
        return r.status, r, noi_dung

    def goi_json(self, pt, duong_dan, body=None, **kw):
        ma, r, nd = self.goi(pt, duong_dan, body, **kw)
        return ma, json.loads(nd.decode("utf-8"))

    def url_file(self, run_id, p):
        return "/api/agent/file?" + urllib.parse.urlencode({"run_id": run_id, "p": p})

    def bat_run(self):
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": "Tạo file Word"})
        self.assertEqual(ma, 200, d)
        return d["run_id"]

    # ---- app.py ----
    def test_app_da_noi_agent(self):
        self.assertIs(app.agent_api, api)
        self.assertEqual(app.FILE_TINH["/agent.js"][0], "agent.js")
        for k, v in {"agent_thu_muc": "", "agent_toi_da_buoc": 20, "agent_tu_duyet": [], "agent_model": "",
                     "agent_gioi_han_giay": 60, "chat_dung_agent": True}.items():
            self.assertEqual(app.CAI_DAT_MAC_DINH[k], v)

    def test_put_settings_khoa_agent(self):
        file_cd = os.path.join(self.tam, "cai_dat.json")
        with mock.patch.object(app, "FILE_CAI_DAT", file_cd), \
                mock.patch.object(app, "doc_cai_dat", lambda: dict(app.CAI_DAT_MAC_DINH)):
            ma, d = self.goi_json("PUT", "/api/settings", {
                "agent_toi_da_buoc": 500, "agent_tu_duyet": ["chay", "xoa_o_c"], "agent_model": " qwen3:8b ",
                "chat_dung_agent": False, "agent_gioi_han_giay": "abc", "khoa_la": 1})
        self.assertEqual(ma, 200, d)
        self.assertEqual(d["agent_toi_da_buoc"], 100)
        self.assertEqual(d["agent_tu_duyet"], ["chay"])
        self.assertEqual(d["agent_model"], "qwen3:8b")
        self.assertIs(d["chat_dung_agent"], False)
        self.assertEqual(d["agent_gioi_han_giay"], 60)
        self.assertNotIn("khoa_la", d)
        with open(file_cd, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["agent_toi_da_buoc"], 100)

    def test_host_origin_sai_bi_403(self):
        ma, d = self.goi_json("GET", "/api/agent/tools", headers={"Host": "evil.com"})
        self.assertEqual(ma, 403)
        ma, d = self.goi_json("GET", "/api/agent/tools", headers={"Origin": "http://evil.com"})
        self.assertEqual(ma, 403)
        ma, _ = self.goi_json("GET", "/api/agent/tools", headers={"Origin": f"http://127.0.0.1:{self.cong}"})
        self.assertEqual(ma, 200)

    def test_route_la_va_sai_phuong_thuc(self):
        ma, d = self.goi_json("GET", "/api/agent/khong_co")
        self.assertEqual(ma, 404)
        self.assertIn("error", d)
        ma, d = self.goi_json("POST", "/api/agent/tools", {})
        self.assertEqual(ma, 405)
        ma, d = self.goi_json("GET", "/api/agent/run")
        self.assertEqual(ma, 405)
        ma, d = self.goi_json("DELETE", "/api/agent/runs/r1")
        self.assertEqual(ma, 405)

    def test_core_chua_co_thi_501(self):
        with mock.patch.object(api, "core", None), mock.patch.dict(sys.modules, {"agent.core": None}):
            ma, d = self.goi_json("GET", "/api/agent/tools")
        self.assertEqual(ma, 501)
        self.assertIn("Agent chưa sẵn sàng", d["error"])
        # core thiếu hàm của mục 12.1 -> 501, không phải 500
        with mock.patch.object(CoreGia, "ds_tool_chat", None):
            ma, d = self.goi_json("GET", "/api/agent/chat-tools")
        self.assertEqual(ma, 501)

    def test_loi_bat_ngo_khong_lam_sap_app(self):
        self.core.loi_bat_ngo = True
        ma, d = self.goi_json("GET", "/api/agent/tools")
        self.assertEqual(ma, 500)
        self.core.loi_bat_ngo = False
        ma, d = self.goi_json("GET", "/api/agent/tools")
        self.assertEqual(ma, 200)
        ma, d = self.goi_json("GET", "/api/hello")
        self.assertEqual(d["app"], "qwen-offline")

    # ---- tools / run ----
    def test_tools(self):
        ma, d = self.goi_json("GET", "/api/agent/tools")
        self.assertEqual(ma, 200)
        self.assertEqual([t["ten"] for t in d], ["tao_docx", "chay_lenh"])
        self.assertEqual(d[0]["thieu"], ["docx"])

    def test_run_400_409(self):
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": "   "})
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run", {})
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": "x", "toi_da_buoc": "nhieu"})
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": "x", "toi_da_buoc": 1000})
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": 5})
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run", ["muc_tieu"])
        self.assertEqual(ma, 400)
        ma, _, _ = self.goi("POST", "/api/agent/run", raw=b"{khong phai json")
        self.assertEqual(ma, 400)
        ma, d = self.goi_json("POST", "/api/agent/run",
                              {"muc_tieu": "Tạo bảng lương", "model": "qwen3:8b", "toi_da_buoc": 5, "thu_muc": ""})
        self.assertEqual(ma, 200, d)
        self.assertEqual(d["run_id"], "r1")
        self.assertEqual(self.core.lan_bat_dau[-1],
                         {"muc_tieu": "Tạo bảng lương", "model": "qwen3:8b", "thu_muc": "", "toi_da_buoc": 5})
        ma, d = self.goi_json("POST", "/api/agent/run", {"muc_tieu": "run thứ hai"})
        self.assertEqual(ma, 409)
        self.assertIn("error", d)

    # ---- events (long-poll) ----
    def test_events_tra_ngay_va_loi(self):
        run_id = self.bat_run()
        ma, d = self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=0")
        self.assertEqual(ma, 200)
        self.assertEqual([s["loai"] for s in d["su_kien"]], ["bat_dau"])
        self.assertIs(d["xong"], False)
        self.assertEqual(self.goi_json("GET", "/api/agent/events?run_id=khong_co&tu=0")[0], 404)
        self.assertEqual(self.goi_json("GET", "/api/agent/events?run_id=..%2Fx&tu=0")[0], 400)
        self.assertEqual(self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=-1")[0], 400)
        self.assertEqual(self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=abc")[0], 400)
        self.assertEqual(self.goi_json("GET", "/api/agent/events?tu=0")[0], 400)

    def test_events_cho_het_gio_va_co_su_kien_moi(self):
        run_id = self.bat_run()
        t0 = time.monotonic()
        ma, d = self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=1&cho=0.4")
        self.assertEqual(ma, 200)
        self.assertEqual(d, {"su_kien": [], "xong": False})
        self.assertLess(time.monotonic() - t0, 2.0)

        threading.Timer(0.6, self.core._them, args=(run_id, "noi_dung"), kwargs={"chu": "Xin chào"}).start()
        t0 = time.monotonic()
        ma, d = self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=1")
        self.assertEqual(ma, 200)
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertEqual(d["su_kien"][0]["chu"], "Xin chào")

        threading.Timer(0.3, self.core.dung, args=(run_id,)).start()
        ma, d = self.goi_json("GET", f"/api/agent/events?run_id={run_id}&tu=2")
        self.assertIs(d["xong"], True)
        self.assertEqual(d["su_kien"][-1]["loai"], "ket_thuc")

    def test_events_client_ngat_thi_tha_luong(self):
        run_id = self.bat_run()
        s = socket.create_connection(("127.0.0.1", self.cong))
        s.sendall((f"GET /api/agent/events?run_id={run_id}&tu=1 HTTP/1.0\r\n"
                   f"Host: 127.0.0.1:{self.cong}\r\n\r\n").encode("ascii"))
        time.sleep(1.5)
        so_lan_truoc = len(self.core.lan_goi_su_kien)
        self.assertGreaterEqual(so_lan_truoc, 2)   # đang long-poll theo từng lát
        s.close()
        time.sleep(2.5)
        so_lan_1 = len(self.core.lan_goi_su_kien)
        time.sleep(2.0)
        self.assertEqual(len(self.core.lan_goi_su_kien), so_lan_1, "luồng long-poll vẫn chạy sau khi client ngắt")
        # server vẫn phục vụ bình thường
        self.assertEqual(self.goi_json("GET", "/api/agent/tools")[0], 200)

    # ---- approve / answer / stop ----
    def test_approve_answer_stop(self):
        run_id = self.bat_run()
        ma, d = self.goi_json("POST", "/api/agent/approve",
                              {"run_id": run_id, "buoc": 1, "quyet_dinh": "dong_y", "ghi_chu": "ok"})
        self.assertEqual((ma, d), (200, {"ok": True}))
        self.assertEqual(self.core.da_duyet[-1], (run_id, 1, "dong_y", "ok"))
        self.assertEqual(self.goi_json("POST", "/api/agent/approve",
                                       {"run_id": run_id, "buoc": 1, "quyet_dinh": "xoa_het"})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/approve",
                                       {"run_id": run_id, "quyet_dinh": "dong_y"})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/approve",
                                       {"run_id": run_id, "buoc": 7, "quyet_dinh": "tu_choi"})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/approve",
                                       {"run_id": "zz", "buoc": 1, "quyet_dinh": "tu_choi"})[0], 404)

        ma, d = self.goi_json("POST", "/api/agent/answer", {"run_id": run_id, "cau_tra_loi": "Có, tiếng Việt"})
        self.assertEqual((ma, d), (200, {"ok": True}))
        self.assertEqual(self.core.da_tra_loi[-1], (run_id, "Có, tiếng Việt"))
        self.assertEqual(self.goi_json("POST", "/api/agent/answer", {"run_id": "zz", "cau_tra_loi": "a"})[0], 404)

        self.assertEqual(self.goi_json("POST", "/api/agent/stop", {"run_id": "zz"})[0], 404)
        self.assertEqual(self.goi_json("POST", "/api/agent/stop", {})[0], 400)
        ma, d = self.goi_json("POST", "/api/agent/stop", {"run_id": run_id})
        self.assertEqual((ma, d), (200, {"ok": True}))
        # đã dừng -> chạy được run mới
        self.assertEqual(self.goi_json("POST", "/api/agent/run", {"muc_tieu": "lần 2"})[0], 200)

    # ---- runs ----
    def test_runs(self):
        run_id = self.bat_run()
        ma, d = self.goi_json("GET", "/api/agent/runs")
        self.assertEqual(ma, 200)
        self.assertEqual(d[0]["run_id"], run_id)
        ma, d = self.goi_json("GET", f"/api/agent/runs/{run_id}")
        self.assertEqual(ma, 200)
        self.assertEqual(d["muc_tieu"], "Tạo file Word")
        self.assertEqual(self.goi_json("GET", "/api/agent/runs/khong_co")[0], 404)
        self.assertEqual(self.goi_json("GET", "/api/agent/runs/..%5C..%5Cx")[0], 400)
        self.assertEqual(self.goi_json("GET", "/api/agent/runs/a.b")[0], 400)

    # ---- file ----
    def test_tai_file_ten_tieng_viet(self):
        run_id = self.bat_run()
        ma, r, nd = self.goi("GET", self.url_file(run_id, self.ten_viet))
        self.assertEqual(ma, 200)
        self.assertEqual(nd, b"noi-dung-docx")
        self.assertEqual(r.getheader("Content-Type"),
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        cd = r.getheader("Content-Disposition")
        self.assertTrue(cd.startswith("attachment;"), cd)
        self.assertIn("filename*=UTF-8''" + urllib.parse.quote(self.ten_viet, safe=""), cd)
        self.assertIn('filename="Bao cao don xin nghi #1.docx"', cd)
        self.assertEqual(r.getheader("Content-Length"), str(len(b"noi-dung-docx")))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")

    def test_tai_file_chong_thoat_duong_dan(self):
        run_id = self.bat_run()
        ngoai = os.path.join(self.tam, "ngoai.txt")
        for core_kiem in (True, False):   # False: core không kiểm -> lớp kiểm của api vẫn phải chặn
            self.core.kiem_duong_dan = core_kiem
            for p in ("../ngoai.txt", "..\\ngoai.txt", "sub/../../ngoai.txt", ngoai, ngoai.replace("\\", "/"),
                      "/" + ngoai, "C:ngoai.txt", "\\\\127.0.0.1\\c$\\Windows\\win.ini", ".git/config",
                      ".GIT\\config"):
                ma, d = self.goi_json("GET", self.url_file(run_id, p))
                self.assertEqual(ma, 403, (core_kiem, p, d))
        self.assertEqual(self.goi_json("GET", self.url_file(run_id, ""))[0], 400)
        self.assertEqual(self.goi_json("GET", self.url_file(run_id, "khong_co.docx"))[0], 404)
        self.assertEqual(self.goi_json("GET", self.url_file(run_id, "sub"))[0], 404)   # thư mục, không tải
        self.assertEqual(self.goi_json("GET", self.url_file("zz", "a.txt"))[0], 404)
        self.assertEqual(self.goi_json("GET", self.url_file("../x", "a.txt"))[0], 400)

    def test_tai_file_chong_junction(self):
        run_id = self.bat_run()
        ngoai = os.path.join(self.tam, "thu_muc_ngoai")
        os.makedirs(ngoai)
        with open(os.path.join(ngoai, "mat.txt"), "w") as f:
            f.write("bi mat")
        lien_ket = os.path.join(self.ws, "lk")
        kq = subprocess.run(["cmd", "/c", "mklink", "/J", lien_ket, ngoai], capture_output=True)
        if kq.returncode != 0:
            self.skipTest("Không tạo được junction")
        try:
            self.core.kiem_duong_dan = False
            ma, d = self.goi_json("GET", self.url_file(run_id, "lk/mat.txt"))
            self.assertEqual(ma, 403, d)
        finally:
            os.rmdir(lien_ket)

    def test_tai_file_run_chat(self):
        os.makedirs(self.ws_chat)
        with open(os.path.join(self.ws_chat, "đơn.docx"), "wb") as f:
            f.write(b"chat-docx")
        with open(os.path.join(self.ws, "khac.txt"), "wb") as f:
            f.write(b"x")
        for hieu_chat in (False, True):   # core chưa hiểu run_id=chat (api tự tính) / core hiểu
            self.core.hieu_chat = hieu_chat
            ma, r, nd = self.goi("GET", self.url_file("chat", "đơn.docx"))
            self.assertEqual((ma, nd), (200, b"chat-docx"), hieu_chat)
            self.assertIn("filename*=UTF-8''%C4%91%C6%A1n.docx", r.getheader("Content-Disposition"))
            self.assertEqual(self.goi_json("GET", self.url_file("chat", "../ws/khac.txt"))[0], 403)
            self.assertEqual(self.goi_json("GET", self.url_file("chat", "../ngoai.txt"))[0], 403)
            self.assertEqual(self.goi_json("GET", self.url_file("chat", "khong.docx"))[0], 404)

    # ---- open ----
    def test_open(self):
        run_id = self.bat_run()
        ma, d = self.goi_json("POST", "/api/agent/open", {"run_id": run_id, "p": self.ten_viet})
        self.assertEqual((ma, d), (200, {"ok": True}))
        self.assertEqual(self.da_mo[-1], os.path.realpath(os.path.join(self.ws, self.ten_viet)))
        ma, d = self.goi_json("POST", "/api/agent/open", {"run_id": run_id})
        self.assertEqual(ma, 200)
        self.assertEqual(self.da_mo[-1], os.path.realpath(self.ws))
        self.assertEqual(self.goi_json("POST", "/api/agent/open", {"run_id": run_id, "p": "../ngoai.txt"})[0], 403)
        self.assertEqual(self.goi_json("POST", "/api/agent/open", {"run_id": run_id, "p": "khong.txt"})[0], 404)
        self.assertEqual(self.goi_json("POST", "/api/agent/open", {"run_id": "zz"})[0], 404)
        self.assertEqual(len(self.da_mo), 2)
        # run_id=chat, không có p -> mở thư mục làm việc hiện hành
        os.makedirs(self.ws_chat)
        ma, d = self.goi_json("POST", "/api/agent/open", {"run_id": "chat"})
        self.assertEqual(ma, 200, d)
        self.assertEqual(self.da_mo[-1], os.path.realpath(self.ws_chat))

    # ---- chat (mục 12.2) ----
    def test_chat_tools(self):
        ma, d = self.goi_json("GET", "/api/agent/chat-tools")
        self.assertEqual(ma, 200)
        self.assertIs(d["bat"], True)
        self.assertIn("giao_agent", [t["function"]["name"] for t in d["tools"]])
        self.cai_dat["chat_dung_agent"] = False
        self.assertIs(self.goi_json("GET", "/api/agent/chat-tools")[1]["bat"], False)
        del self.cai_dat["chat_dung_agent"]
        self.assertIs(self.goi_json("GET", "/api/agent/chat-tools")[1]["bat"], True)

    def test_chat_tools_gon(self):
        """Mục 13.2: ?gon=1 -> bộ tool gọn; không có gon -> như cũ (gọi core không truyền gon)."""
        ma, d = self.goi_json("GET", "/api/agent/chat-tools")
        self.assertEqual(ma, 200)
        self.assertIs(d["gon"], False)
        self.assertEqual([t["function"]["name"] for t in d["tools"]], CHAT_TOOLS[:2] + ["giao_agent"])
        ma, d = self.goi_json("GET", "/api/agent/chat-tools?gon=1")
        self.assertEqual(ma, 200)
        self.assertIs(d["gon"], True)
        self.assertIs(d["bat"], True)
        self.assertEqual([t["function"]["name"] for t in d["tools"]], CHAT_TOOLS_GON + ["giao_agent"])
        self.assertIs(self.goi_json("GET", "/api/agent/chat-tools?gon=0")[1]["gon"], False)
        self.assertIs(self.goi_json("GET", "/api/agent/chat-tools?gon=true")[1]["gon"], True)
        self.assertEqual(self.core.lan_ds_tool_chat, [False, True, False, True])

    def test_tool_markdown(self):
        ma, d = self.goi_json("POST", "/api/agent/tool",
                              {"ten": "markdown_sang_docx", "tham_so": {"markdown": "# Đơn", "duong_dan": "đơn.docx"}})
        self.assertEqual(ma, 200, d)
        self.assertIs(d["ok"], True)
        self.assertEqual(d["files"][0]["p"], "đơn.docx")
        for ten in ("markdown_sang_xlsx", "markdown_sang_pdf"):
            ma, d = self.goi_json("POST", "/api/agent/tool", {"ten": ten, "tham_so": {"markdown": "| a |"}})
            self.assertEqual(ma, 200, (ten, d))   # tool thuộc CHAT_TOOLS (core giả trả thiếu thư viện)
        self.assertEqual(self.core.lan_chay_tool[-1][0], "markdown_sang_pdf")

    def test_cai_dat_chat_tool_gon(self):
        self.assertEqual(app.CAI_DAT_MAC_DINH["chat_tool_gon"], "auto")
        for gui, mong in (("bat", "bat"), ("tat", "tat"), ("auto", "auto"), ("linh tinh", "auto"), (1, "auto")):
            cd = dict(app.CAI_DAT_MAC_DINH, chat_tool_gon=gui)
            self.assertEqual(app.chuan_hoa_cai_dat_agent(cd)["chat_tool_gon"], mong, gui)

    def test_tool_chat_va_tai_file(self):
        ten = "đơn xin nghỉ phép & lý do.docx"
        ma, d = self.goi_json("POST", "/api/agent/tool", {"ten": "tao_docx", "tham_so": {"duong_dan": ten}})
        self.assertEqual(ma, 200, d)
        self.assertIs(d["ok"], True)
        self.assertEqual(d["files"][0]["p"], ten)
        url = d["files"][0]["url"]
        self.assertTrue(url.startswith("/api/agent/file?run_id=chat&p="), url)
        ma, r, nd = self.goi("GET", url)
        self.assertEqual((ma, nd), (200, b"PK-gia-docx"))
        # tham_so dạng chuỗi JSON, thu_muc chuyển nguyên cho core
        ma, d = self.goi_json("POST", "/api/agent/tool",
                              {"ten": "doc_docx", "tham_so": json.dumps({"duong_dan": "a.docx"}), "thu_muc": "D:\\x"})
        self.assertEqual(ma, 200)
        self.assertEqual((d["ok"], d["ma"], d["files"]), (False, "thieu_thu_vien", []))
        self.assertEqual(self.core.lan_chay_tool[-1], ("doc_docx", {"duong_dan": "a.docx"}, "D:\\x"))
        # lỗi tham số
        self.assertEqual(self.goi_json("POST", "/api/agent/tool", {"ten": "chay_lenh", "tham_so": {}})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/tool", {"tham_so": {}})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/tool", {"ten": "tao_docx", "tham_so": [1]})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/tool", {"ten": "tao_docx", "tham_so": "{x"})[0], 400)

    # ---- deps ----
    def test_deps(self):
        ma, d = self.goi_json("GET", "/api/agent/deps")
        self.assertEqual(ma, 200)
        self.assertEqual(d[0]["goi"], "python-docx")

        ma, r, nd = self.goi("POST", "/api/agent/deps/install", {"goi": ["python-docx"]})
        self.assertEqual(ma, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("application/x-ndjson"))
        dong = [json.loads(x) for x in nd.decode("utf-8").splitlines() if x.strip()]
        self.assertEqual(dong[0], {"dong": "Collecting python-docx"})
        self.assertEqual(dong[1]["dong"], "Successfully installed python-docx-1.1.0 (đã cài)")
        self.assertEqual(dong[-1], {"xong": True, "ok": True})
        self.assertEqual(self.deps.lan_cai[-1], ["python-docx"])

        ma, r, nd = self.goi("POST", "/api/agent/deps/install", {})
        self.assertEqual(ma, 200)
        self.assertIsNone(self.deps.lan_cai[-1])   # rỗng = tất cả

        self.assertEqual(self.goi_json("POST", "/api/agent/deps/install", {"goi": ["virus-pkg"]})[0], 400)
        self.assertEqual(self.goi_json("POST", "/api/agent/deps/install", {"goi": "python-docx"})[0], 400)

    def test_deps_cai_loi(self):
        def cai_loi(goi, ghi_dong):
            ghi_dong("ERROR: No module named pip")
            raise OSError("pip hỏng")
        self.deps.cai = cai_loi
        ma, r, nd = self.goi("POST", "/api/agent/deps/install", {})
        dong = [json.loads(x) for x in nd.decode("utf-8").splitlines() if x.strip()]
        self.assertEqual(ma, 200)
        self.assertEqual(dong[-1], {"xong": True, "ok": False})
        self.assertIn("pip hỏng", dong[-2]["dong"])

    def test_deps_chua_co_thi_501(self):
        with mock.patch.object(api, "deps", None), mock.patch.dict(sys.modules, {"agent.deps": None}):
            self.assertEqual(self.goi_json("GET", "/api/agent/deps")[0], 501)
            self.assertEqual(self.goi_json("POST", "/api/agent/deps/install", {})[0], 501)


class TestTienIch(unittest.TestCase):
    def test_ten_ascii(self):
        self.assertEqual(api._ten_ascii('Đơn "xin" nghỉ.docx'), "Don _xin_ nghi.docx")
        self.assertEqual(api._ten_ascii("日本.pdf"), "__.pdf")
        cd = api._content_disposition("Bảng lương.xlsx")
        cd.encode("latin-1")   # header HTTP phải mã hóa được latin-1
        self.assertIn("filename*=UTF-8''B%E1%BA%A3ng%20l%C6%B0%C6%A1ng.xlsx", cd)

    def test_mime(self):
        self.assertEqual(api._mime("a.PDF"), "application/pdf")
        self.assertEqual(api._mime("a.xlsx"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertEqual(api._mime("a.khong_ro"), "application/octet-stream")


if __name__ == "__main__":
    unittest.main()
