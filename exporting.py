"""Export the exact analysis state last rendered in the dashboard."""
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from charts import INK, PAPER, SOFT, heat_norm, heat_row_labels, render, snapshot_lines
from web_charts import heat_panel


def save_pdf(destination, view):
    lines = snapshot_lines(view)
    if view.trend_ranges:
        for i,span in enumerate(view.trend_ranges):
            label = "AB"[i] if view.kind=="compare" else "统计"
            if span:
                lines.append(f"{label} 趋势范围：{span[0]} 至 {span[1]}，按{view.grain}")
    with PdfPages(destination, metadata={"Title":"消费分析简报"}) as report:
        # 筛选信息以可搜索的文字单列，图表页保留全部图形。
        for offset in range(0, len(lines), 20):
            page = Figure(figsize=(8.27, 11.69), facecolor=PAPER)
            page.text(.09,.91,"消费分析简报", fontsize=24, fontweight="bold", color=INK)
            page.text(.09,.85,"自由对比" if view.kind=="compare" else f"消费总览 · 按{view.grain}汇总",
                      fontsize=14,color=SOFT)
            for i,line in enumerate(lines[offset:offset+20]):
                page.text(.09,.80-i*.029,line, fontsize=11, color=INK)
            report.savefig(page)
        page = Figure(figsize=(11.69,8.27),layout="constrained")
        render(page,view)
        report.savefig(page)
        if view.kind=="compare":
            rows = max(len(heat_row_labels(s,view.heat_grain)) for s in view.summaries)
            norm = heat_norm(*view.summaries,view.heat_grain)
            for start in range(0,rows,24):
                page,_ = heat_panel(view,1050,start,start+24,norm=norm)
                report.savefig(page)
