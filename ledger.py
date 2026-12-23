"""账单解析、金额校验、自然日统计。内部金额统一为整数分。"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import csv
from io import StringIO
from pathlib import Path
import re
from unicodedata import normalize

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

COLUMNS = ("日期", "类别", "金额")
CATEGORIES = ("餐饮", "交通", "生活", "教育", "娱乐", "购物", "转账", "理财", "其他")
CATEGORY_ALIASES = {"学习": "教育", "教育培训": "教育",
                    "红包": "转账", "发红包": "转账", "微信红包": "转账",
                    "转账红包": "转账", "转账/红包": "转账"}


def normalize_category(value):
    name = normalize("NFKC", str(value)).strip()
    return name if name in CATEGORIES else CATEGORY_ALIASES.get(name, "其他")


def check_span(first,last,subject="账单"):
    # 以起始日的十周年为开区间边界。闰日以十周年当年的 3 月 1 日为边界。
    year = first.year+10
    try:
        boundary = first.replace(year=year)
    except ValueError:
        boundary = date(year,3,1)
    if last>=boundary:
        raise ValueError(f"{subject}超出上限：日期跨度最多为十年。")


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError("日期格式应为 YYYY-MM-DD。")
    return date.fromisoformat(text)


def amount_cents(value):
    # Excel 数值单元格以数值读取，文本只接受普通十进制金额。
    text = str(value).strip()
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", text):
        raise ValueError("金额格式有误")
    cents = int(Decimal(text) * 100)
    if cents <= 0:
        raise ValueError("仅统计正数支出")
    return cents


@dataclass
class Account:
    rows: pd.DataFrame
    read: int
    rejected: int
    first: date
    last: date
    categories: tuple
    label: str
    coverage: str


def read_table(path):
    """CSV 先计数并过滤列数错误的行，再由 pandas 读取。"""
    kind = path.suffix.lower()
    if kind == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = csv.reader(file, strict=True)
            header = next(rows, [])
            buffer = StringIO()
            writer = csv.writer(buffer)
            read = 0
            for row in rows:
                read += 1
                if len(row) == len(header):
                    writer.writerow(row)
        buffer.seek(0)
        frame = (pd.read_csv(buffer, header=None, dtype=object, keep_default_na=False,
                             skip_blank_lines=False) if buffer.getvalue() else pd.DataFrame())
        return header, frame, read
    elif kind == ".xlsx":
        try:
            raw = pd.read_excel(path, sheet_name=0, header=None, dtype=object,
                                keep_default_na=False, engine="openpyxl")
        except (BadZipFile, InvalidFileException, KeyError) as error:
            raise ValueError("无法打开这个 Excel 文件，请检查格式。") from error
        return (raw.iloc[0].tolist(), raw.iloc[1:], len(raw)-1) if len(raw) else ([], raw, 0)
    else:
        raise ValueError("请选择 UTF-8 CSV 或 .xlsx 文件。")


def load_account(path, known_coverage=None):
    path = Path(path)
    header, frame, read = read_table(path)
    header = [str(value or "").strip() for value in header]
    if not all(header.count(name) == 1 for name in COLUMNS):
        raise ValueError("表头必须分别包含日期、类别、金额，且不能重名。")
    rows = frame.reindex(columns=[header.index(name) for name in COLUMNS]).copy()
    rows.columns = ["日期", "类别", "金额分"]
    rows["日期"] = pd.to_datetime(rows["日期"].map(lambda value: checked(parse_date, value)))
    rows["类别"] = rows["类别"].map(normalize_category)
    rows["金额分"] = rows["金额分"].map(lambda value: checked(amount_cents, value))
    rows = rows.dropna()
    rows = rows[rows["日期"].dt.year.between(1900, 2100)]
    if rows.empty:
        raise ValueError(f"读取 {read} 条，保留 0 条，过滤 {read} 条；没有可分析的正数支出。")
    rows = rows.astype({"金额分": "int64"})
    inferred = (rows["日期"].min().date(), rows["日期"].max().date())
    first, last = known_coverage or inferred
    check_span(first,last)
    return Account(rows, read, read - len(rows), first, last,
                   CATEGORIES, path.name,
                   "示例账单完整覆盖" if known_coverage else "按有效记录首末日期推定")


def checked(parser, value):
    try:
        result = parser(value)
        return result if not isinstance(result, date) or 1900 <= result.year <= 2100 else None
    except (ValueError, InvalidOperation):
        return None


@dataclass(frozen=True)
class Filter:
    start: date
    end: date
    categories: tuple

    def __post_init__(self):
        if self.start > self.end:
            raise ValueError("开始日期不能晚于结束日期。")
        if not self.categories:
            raise ValueError("请至少选择一个消费类别。")
        if not 1900 <= self.start.year <= self.end.year <= 2100:
            raise ValueError("日期年份须在 1900 到 2100 之间。")
        check_span(self.start,self.end,"所选筛选区间")


@dataclass
class Summary:
    selection: Filter
    daily: pd.Series
    by_category: pd.Series
    by_day_category: pd.Series
    count: int

    @property
    def total(self):
        return int(self.by_category.sum())

    @property
    def days(self):
        return int(self.daily.notna().sum())

    @property
    def requested_days(self):
        return len(self.daily)

    @property
    def average(self):
        return self.total / self.days if self.days else None

    def detail(self, day):
        key = pd.Timestamp(day)
        if key not in self.daily or pd.isna(self.daily.loc[key]):
            return None
        return {category: int(self.by_day_category.get((key, category), 0))
                for category in self.selection.categories}


def summarize(account, selection):
    days = pd.date_range(selection.start, selection.end, freq="D")
    covered = (days >= pd.Timestamp(account.first)) & (days <= pd.Timestamp(account.last))
    rows = account.rows
    subset = rows[rows["日期"].between(days[0], days[-1]) &
                  rows["类别"].isin(selection.categories)]
    daily = subset.groupby("日期")["金额分"].sum().reindex(days, fill_value=0)
    # 覆盖内无消费按零算；覆盖外用缺失值保留，避免进入日均分母。
    daily = daily.where(covered).astype("Int64")
    by_category = subset.groupby("类别")["金额分"].sum().reindex(selection.categories, fill_value=0)
    return Summary(selection, daily, by_category,
                   subset.groupby(["日期", "类别"])["金额分"].sum(), len(subset))


def trend_series(summary, grain):
    if grain == "日":
        return summary.daily
    frequency = {"周": "W-SUN", "月": "M", "年": "Y"}[grain]
    grouped = summary.daily.groupby(summary.daily.index.to_period(frequency)).sum(min_count=1)
    # 周/月/年从各自然区间的开头标示，首末桶只含用户所选日期。
    grouped.index = grouped.index.to_timestamp()
    return grouped
