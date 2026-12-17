# -*- coding: utf-8 -*-
"""
Kiểu dữ liệu dùng chung giữa các module agent. ĐÂY LÀ HỢP ĐỒNG (API) - đổi gì phải cập nhật DESIGN_AGENT.md trước.
Chỉ dùng thư viện chuẩn.
"""
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

NHOM_DOC = "doc"                  # chỉ đọc
NHOM_GHI = "ghi"                  # tạo/sửa file trong thư mục làm việc
NHOM_CHAY = "chay"                # chạy lệnh / script
NHOM_DIEU_KHIEN = "dieu_khien"    # điều khiển chuột, phím, cửa sổ, phần mềm khác
CAC_NHOM = (NHOM_DOC, NHOM_GHI, NHOM_CHAY, NHOM_DIEU_KHIEN)


class LoiTool(Exception):
    """Lỗi có chủ đích của tool. Core bắt lại và gửi thông báo này cho model để nó tự sửa."""

    def __init__(self, thong_bao: str, ma: str = "loi"):
        super().__init__(thong_bao)
        self.thong_bao = thong_bao
        self.ma = ma  # loi | thieu_thu_vien | het_gio | bi_cam | khong_tim_thay | tham_so


@dataclass
class Ctx:
    """Ngữ cảnh truyền cho mọi tool."""
    run_id: str
    goc: str                                  # thư mục làm việc (đường dẫn tuyệt đối, đã realpath)
    dung: threading.Event                     # được set khi người dùng bấm Dừng -> tool dài phải kiểm tra và thoát sớm
    model: str = ""
    cai_dat: Dict[str, Any] = field(default_factory=dict)   # bản sao cai_dat.json lúc bắt đầu chạy
    tien_do: Callable[[str], None] = lambda s: None          # tool gọi để báo tiến độ (hiện trên giao diện)


@dataclass
class ToolDef:
    ten: str                                  # snake_case không dấu, duy nhất. Ví dụ "tao_docx"
    mo_ta: str                                # tiếng Việt, 1-2 câu, nói rõ khi nào dùng (model đọc câu này)
    tham_so: Dict[str, Any]                   # JSON Schema {"type":"object","properties":{...},"required":[...]}
    nhom: str                                 # một trong CAC_NHOM
    ham: Callable[[Dict[str, Any], Ctx], Dict[str, Any]]
    thu_vien: List[str] = field(default_factory=list)  # tên module import cần có (vd ["docx"]); thiếu -> tool 'chưa sẵn sàng'

    def schema_ollama(self) -> Dict[str, Any]:
        return {"type": "function",
                "function": {"name": self.ten, "description": self.mo_ta, "parameters": self.tham_so}}


def ok(ketqua: str = "", files: Optional[List[str]] = None, **them) -> Dict[str, Any]:
    """Kết quả thành công. files = đường dẫn TƯƠNG ĐỐI so với ctx.goc của các file đã tạo/sửa."""
    d = {"ok": True, "ketqua": ketqua, "files": files or [], "loi": ""}
    d.update(them)
    return d


def loi(thong_bao: str, ma: str = "loi") -> Dict[str, Any]:
    return {"ok": False, "ketqua": "", "files": [], "loi": thong_bao, "ma": ma}
