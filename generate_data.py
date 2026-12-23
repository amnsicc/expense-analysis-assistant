"""生成可重复的演示账单和导入模板。"""
import argparse
from calendar import monthrange
import csv
from datetime import date, timedelta
from pathlib import Path
import random

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parent
FIRST, LAST = date(2025, 1, 1), date(2026, 12, 31)
HEADER = ("日期", "类别", "金额")


def sample():
    rng = random.Random(726)
    rows = []
    day = FIRST
    while day <= LAST:
        if rng.random() > .08 or day in (FIRST, LAST):
            weekend = day.weekday() >= 5
            entries = [("餐饮", rng.randint(17, 42))]
            for category, probability, low, high in (
                ("生活", .29, 8, 62), ("交通", .38, 2, 20),
                ("教育", .23, 4, 48),
                ("娱乐", .67 if weekend else .23, 12, 70)
            ):
                if rng.random() < probability:
                    entries.append((category, rng.randint(low, high)))
            for category, units in entries:
                cents = rng.randrange(100)
                rows.append((day.isoformat(), category, f"{units}.{cents:02d}"))
        day += timedelta(days=1)
    # 加入固定高峰，便于复现演示结果。
    rows.extend([("2026-11-07", "娱乐", "178.00"), ("2026-12-12", "娱乐", "260.00"),
                 ("2026-12-19", "生活", "189.00")])
    return sorted(rows)


def main():
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    rows = sample()
    for name, records in (
        ("两年模拟账单.csv", rows),
        ("三列导入模板.csv", [(LAST.isoformat(), "餐饮", "19.50")]),
    ):
        with (data / name).open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(HEADER)
            writer.writerows(records)
    book = Workbook()
    sheet = book.active
    sheet.title = "消费记录"
    sheet.append(HEADER)
    sheet.append([date(2026, 12, 1), "教育", 29.90])
    sheet.append([date(2026, 12, 3), "餐饮", 24])
    sheet.append([date(2026, 12, 5), "娱乐", "abc"])
    sheet.append([date(2026, 12, 6), "交通", -5])
    sheet.freeze_panes = "A2"
    for name, width in zip("ABC", (16, 15, 12)):
        sheet.column_dimensions[name].width = width
    book.save(data / "三列导入模板与清洗示例.xlsx")


def ten_year_sample():
    rng = random.Random(20172026)
    rows = []
    for year in range(2017, 2027):
        for month in range(1, 13):
            days = monthrange(year, month)[1]
            # 年份、月份和假期影响日常开销，金额由逐笔交易累加。
            scale = (1+.024*(year-2021))*rng.uniform(.83,1.16)

            def add(day, category, low, high, factor=1):
                amount = round(rng.triangular(low,high,low+(high-low)*.34)*factor,2)
                rows.append((date(year,month,day),category,amount))

            for day in range(1,days+1):
                stamp = date(year,month,day)
                if rng.random() < .91 or stamp in (date(2017,1,1),date(2026,12,31)):
                    add(day,"餐饮",18,76,scale)
                    if rng.random()<.28:
                        add(day,"餐饮",6,32,scale)
                if rng.random()<.48:
                    add(day,"交通",2,21,scale)
                if rng.random()<(.43 if stamp.weekday()>=5 else .13):
                    add(day,"娱乐",19,135,scale)

            # 定期开销与不定期的消费、红包和理财转出。
            add(1,"生活",570,1160,scale)
            for category,count,low,high in (
                ("生活",rng.randint(3,7),16,108),("购物",rng.randint(0,6),29,285),
                ("教育",rng.randint(0,3),23,180),("转账",rng.randint(0,4),10,150),
                ("理财",rng.choices([0,1,2],[4,5,1])[0],60,620),
                ("其他",rng.randint(0,3),15,105),
            ):
                for _ in range(count):
                    add(rng.randint(2,days),category,low,high,scale)
            if month in (3,9) and rng.random()<.68:
                add(rng.randint(1,12),"教育",160,690,scale)
            if month==2 and rng.random()<.81:
                add(rng.randint(1,18),"转账",80,400)
            if month in (7,8,10) and rng.random()<(.15 if year in (2020,2021) else .43):
                start = rng.randint(4,15)
                long_trip = rng.random()<.32
                if long_trip:
                    add(start-2,"交通",2300,3700)
                    add(start,"生活",2800,4200)
                    for day in range(start,start+6):
                        add(day,"餐饮",95,235)
                        add(day,"娱乐",180,420)
                else:
                    add(start-1,"交通",310,1300)
                    add(start,"生活",460,1800)
                    for day in range(start,start+3):
                        add(day,"餐饮",60,150)
                        add(day,"娱乐",80,270)
    return sorted(rows,key=lambda row: row[0])


def write_ten_year_workbook(path):
    book = Workbook()
    sheet = book.active
    sheet.title = "消费记录"
    sheet.append(HEADER)
    for day,category,amount in ten_year_sample():
        sheet.append((day,category,amount))
        sheet.cell(sheet.max_row,1).number_format = "yyyy-mm-dd"
        sheet.cell(sheet.max_row,3).number_format = "#,##0.00"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column,width in zip("ABC",(17,14,16)):
        sheet.column_dimensions[column].width = width
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF",bold=True)
        cell.fill = PatternFill("solid",fgColor="243752")
    book.save(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ten-year",type=Path,help="十年 Excel 的输出路径")
    args = parser.parse_args()
    if args.ten_year:
        write_ten_year_workbook(args.ten_year)
    else:
        main()
