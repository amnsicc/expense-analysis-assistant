"""Local HTTP entry point for the Python spending dashboard."""
from collections import OrderedDict
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4
import argparse
import csv
import json
import sys
import webbrowser

ROOT = Path(__file__).resolve().parent
# Windows 嵌入式运行时固定了模块搜索路径。
sys.path.insert(0, str(ROOT))

from charts import View, money
from exporting import save_pdf
from ledger import Filter, load_account, parse_date, summarize
from web_charts import TITLES, configure_fonts, heat_details, render_web

DATA = ROOT / "data"
TEMPLATES = {"csv": DATA / "三列导入模板.csv", "xlsx": DATA / "三列导入模板与清洗示例.xlsx"}
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/chips.css": ("chips.css", "text/css; charset=utf-8"),
}
MAX_UPLOAD = 8 * 1024 * 1024


def describe(account, key):
    return {"id": key, "label": account.label, "first": str(account.first),
            "last": str(account.last), "coverage": account.coverage, "read": account.read,
            "kept": len(account.rows), "rejected": account.rejected,
            "categories": account.categories}


def trend_ranges(request,summaries):
    ranges = request.get("trendRanges")
    if ranges is None:
        return None
    if not isinstance(ranges,list) or len(ranges)!=len(summaries):
        raise ValueError("趋势日期范围有误。")
    spans = []
    for span,summary in zip(ranges,summaries):
        if span is None:
            spans.append(None)
            continue
        if not isinstance(span,list) or len(span)!=2:
            raise ValueError("趋势日期范围有误。")
        start,end = map(parse_date,span)
        if not summary.selection.start<=start<=end<=summary.selection.end:
            raise ValueError("趋势日期超出筛选范围。")
        spans.append((start,end))
    return tuple(spans)


def make_view(account, request):
    kind, grain = request["page"], request.get("grain", "日")
    if kind not in ("overview", "compare") or grain not in ("日","周","月","年"):
        raise ValueError("无法识别这个分析页面。")
    raw = request["filters"]
    if not isinstance(raw, list) or len(raw) != (1 if kind=="overview" else 2):
        raise ValueError("筛选条件数量有误。")
    summaries = []
    for item in raw:
        categories = item["categories"]
        if not isinstance(categories, list) or any(c not in account.categories for c in categories):
            raise ValueError("所选类别不属于当前账单。")
        chosen = tuple(c for c in account.categories if c in categories)
        summaries.append(summarize(account, Filter(parse_date(item["start"]), parse_date(item["end"]), chosen)))
    heat_grain = request.get("heatGrain","日")
    trend_kind = request.get("trendKind","period")
    if heat_grain not in ("日","月","年") or trend_kind not in ("period","cumulative"):
        raise ValueError("图表模式有误。")
    allowed = (kind=="compare" and all(s.days for s in summaries) and
               summaries[0].selection.categories==summaries[1].selection.categories)
    coverage = f"{account.coverage}：{account.first} 至 {account.last}"
    return (View(kind, tuple(summaries), account.label, coverage, grain,
                 bool(request.get("difference") and allowed), heat_grain,trend_kind,trend_ranges(request,summaries)), allowed)


def analyze(account, request, plot_lock):
    view, allowed = make_view(account, request)
    summaries = [{"total": money(s.total if s.days else None), "average": money(s.average),
                  "count": s.count, "covered": s.days, "days": s.requested_days} for s in view.summaries]
    delta = None
    if view.kind=="compare" and all(s.days for s in view.summaries):
        a, b = view.summaries
        delta = {"total":money(a.total-b.total),"average":money(a.average-b.average)}
    with plot_lock:
        chart = render_web(view,size=figure_size(request),trend_only=request.get("trendOnly") is True)
    return {"summaries": summaries, "delta": delta, "allowsDifference": allowed,
            "difference": view.difference,
            "charts": chart, "fixed": selected_detail(view,request.get("fixed"))}


def selected_detail(view, fixed):
    if view.kind!="compare" or not isinstance(fixed,dict) or fixed.get("group") not in ("A","B"):
        return None
    group = fixed["group"]
    day = parse_date(fixed.get("day"))
    summary = view.summaries["AB".index(group)]
    import pandas as pd
    stamp = pd.Timestamp(day)
    values, totals = heat_details(summary,view.heat_grain)
    if stamp not in values:
        return None
    value = values[stamp]
    label = stamp.strftime({"日":"%Y-%m-%d","月":"%Y-%m","年":"%Y"}[view.heat_grain])
    return {"group":group,"day":str(day),"label":label,
            "total": "账单无覆盖" if pd.isna(value) else money(value),
            "rows": [] if pd.isna(value) else [[name,money(totals.get((stamp,name),0))]
                                              for name in summary.selection.categories]}


def figure_size(request):
    return (min(1900,max(320,int(request.get("width",1200)))),
            min(1200,max(380,int(request.get("height",640)))))


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, port):
        self.accounts = OrderedDict()
        self.account_lock = Lock()
        # Matplotlib 的字体和渲染状态由并发请求共享。
        self.plot_lock = Lock()
        super().__init__(("127.0.0.1", port), Handler)

    def account(self, key):
        with self.account_lock:
            return self.accounts.get(key)

    def add_account(self, key, account):
        with self.account_lock:
            self.accounts[key] = account
            if len(self.accounts) > 12:
                self.accounts.popitem(last=False)


class Handler(BaseHTTPRequestHandler):
    # 浏览器可能提前建立连接。为空闲连接和未传完的请求设置读写超时。
    timeout = 20

    def send(self, data, kind, status=HTTPStatus.OK, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(filename))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionError, TimeoutError):
            pass

    def json(self, value, status=HTTPStatus.OK):
        self.send(json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def local(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in hosts and (not origin or origin in {"http://"+host for host in hosts}):
            return True
        self.json({"error": "请从本机地址打开看板。"}, HTTPStatus.FORBIDDEN)
        return False

    def do_GET(self):
        if not self.local():
            return
        path = urlsplit(self.path).path
        if path in FILES:
            name, mime = FILES[path]
            self.send((ROOT/"static"/name).read_bytes(), mime)
        elif path == "/favicon.ico":
            self.send(b"", "image/x-icon", HTTPStatus.NO_CONTENT)
        elif path.startswith("/api/account/"):
            key = path.rsplit("/",1)[1]
            account = self.server.account(key)
            if account is not None:
                self.json(describe(account,key))
            else:
                self.json({"error":"账单会话已过期，请重新导入。"}, HTTPStatus.NOT_FOUND)
        elif path.startswith("/templates/") and path.rsplit("/",1)[1] in TEMPLATES:
            name = TEMPLATES[path.rsplit("/",1)[1]]
            self.send(name.read_bytes(), "application/octet-stream", filename=name.name)
        else:
            self.json({"error":"页面不存在。"}, HTTPStatus.NOT_FOUND)

    def body(self, maximum):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= maximum:
            raise ValueError(f"请求内容为空或超出 {maximum//1024} KB。")
        return self.rfile.read(length)

    def upload(self):
        label = Path(unquote(self.headers.get("X-File-Name", ""))).name
        content = self.body(MAX_UPLOAD)
        with TemporaryDirectory() as temp:
            suffix = Path(label).suffix.lower()
            path = Path(temp) / ("upload"+suffix)
            path.write_bytes(content)
            account = replace(load_account(path),label=label)
        key = uuid4().hex
        self.server.add_account(key, account)
        self.json(describe(account,key))

    def do_POST(self):
        if not self.local():
            return
        try:
            if self.path == "/api/import":
                self.upload()
                return
            req = json.loads(self.body(256*1024))
            account = self.server.account(req["account"])
            if account is None:
                raise ValueError("账单会话已过期，请重新导入。")
            if self.path == "/api/analyze":
                self.json(analyze(account, req, self.server.plot_lock))
            elif self.path == "/api/export":
                view, _ = make_view(account, req)
                name = "消费总览" if view.kind=="overview" else "A-B消费对比"
                if req.get("format") == "pdf":
                    result = BytesIO()
                    with self.server.plot_lock:
                        save_pdf(result, view)
                    self.send(result.getvalue(), "application/pdf", filename=name+".pdf")
                elif req.get("format") == "png" and req.get("chart") in range(len(TITLES[view.kind])):
                    index = req["chart"]
                    with self.server.plot_lock:
                        image = render_web(view,index,figure_size(req))
                    self.send(image, "image/png", filename=f"{name}-{index+1}.png")
                else:
                    raise ValueError("无法识别导出格式。")
            else:
                self.json({"error":"接口不存在。"}, HTTPStatus.NOT_FOUND)
        except (ConnectionError, TimeoutError):
            return
        except (ValueError, KeyError, TypeError, OSError, csv.Error) as error:
            self.json({"error": str(error) or "请求无效。"}, HTTPStatus.BAD_REQUEST)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8766)
    parser.add_argument("--open",action="store_true",help="在默认浏览器打开")
    args = parser.parse_args()
    configure_fonts()
    with DashboardServer(args.port) as server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"消费分析助手  {address}",flush=True)
        if args.open:
            webbrowser.open(address)
        server.serve_forever()
