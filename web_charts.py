"""用同一组 Matplotlib 图表生成浏览器 SVG、悬停坐标和导出文件。"""
from io import BytesIO
from pathlib import Path
import os

from matplotlib import rcParams
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import fontManager
from matplotlib.transforms import Bbox
import pandas as pd

from charts import (A, B, draw_categories, draw_heatmaps, draw_overview_bar, draw_overview_pie,
                    draw_trend, heat_periods, heat_row_labels, money, overview_categories)

TITLES = {
    "overview": ("消费趋势", "类别支出", "消费构成"),
    "compare": ("累计支出", "类别对比", "A 消费日历", "B 消费日历", "两组消费日历"),
}


def configure_fonts():
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyh.ttc"
    if path.is_file():
        fontManager.addfont(path)
        rcParams["font.family"] = ["Microsoft YaHei", "DejaVu Sans"]
    rcParams.update({"axes.unicode_minus": False, "pdf.fonttype": 42, "svg.fonttype": "none"})


class PlotCoordinates:
    def __init__(self, box):
        self.box = box

    def point(self, x, y):
        return [round((x-self.box.x0)/self.box.width*100, 4),
                round((self.box.y1-y)/self.box.height*100, 4)]

    def rect(self, box):
        left, top = self.point(box.x0, box.y1)
        right, bottom = self.point(box.x1, box.y0)
        return [left, top, right, bottom]

    def data(self, ax, x, y):
        return self.point(*ax.transData.transform((x, y)))


def trend_hits(view, ax, coords):
    series = ax.trend_buckets
    points = []
    for i in range(max(map(len,series),default=0)):
        x,_ = coords.data(ax,i,0)
        marks,lines,spans,amounts = [],[],[],[]
        for j,buckets in enumerate(series):
            group = "AB"[j]+" · " if view.kind=="compare" else ""
            if i>=len(buckets):
                spans.append(None)
                lines.append(group+"无对应时段")
                continue
            first,last,amount = buckets[i]
            spans.append([first.strftime("%Y-%m-%d"),last.strftime("%Y-%m-%d")])
            label = spans[-1][0] if first==last else " 至 ".join(spans[-1])
            if pd.isna(amount):
                lines.append(group+label+"  账单无覆盖")
                continue
            amounts.append(amount)
            lines.append(group+label+"  "+money(amount))
            marks.append([coords.data(ax,i,amount/100)[1],(A,B)[j]])
        if len(amounts)==2:
            lines.append("A − B  "+money(amounts[0]-amounts[1]))
        points.append([x,marks,lines,spans])
    return points


def bar_hits(view, ax, coords):
    names = getattr(ax, "hover_categories", ())
    hits = []
    bounds = coords.rect(ax.bbox)
    for i, name in enumerate(names):
        lines = [name]
        if view.kind == "overview":
            lines.append(money(ax.hover_amounts[i]))
        elif view.difference:
            a, b = view.summaries
            lines += [f"A − B  {money(a.by_category[name]-b.by_category[name])}"]
        else:
            for group, s in zip("AB", view.summaries):
                label = ("未纳入" if name not in s.by_category else "账单无覆盖"
                         if not s.days else money(s.by_category[name]))
                lines.append(f"{group}  {label}")
        top = coords.data(ax, 0, i-.46)[1]
        bottom = coords.data(ax, 0, i+.46)[1]
        hits.append([[bounds[0], max(bounds[1],top), bounds[2], min(bounds[3],bottom)], lines])
    return hits


def pie_hits(ax, coords):
    hits = []
    amounts = getattr(ax, "hover_amounts", ())
    total = sum(amount for _, amount in amounts)
    for wedge, (name, amount) in zip(ax.patches, amounts):
        x, y = coords.data(ax, *wedge.center)
        right, top = coords.data(ax, wedge.center[0]+wedge.r, wedge.center[1]+wedge.r)
        hits.append([[x,y,right-x,y-top,wedge.theta1,wedge.theta2],
                     [name, f"{money(amount)}  ·  {amount/total:.1%}"]])
    return hits


def heat_details(summary,grain):
    values = heat_periods(summary,grain)
    totals = summary.by_day_category
    if grain!="日":
        dates = totals.index.get_level_values(0).to_period({"月":"M","年":"Y"}[grain]).to_timestamp()
        totals = totals.groupby([dates,totals.index.get_level_values(1)]).sum()
    return values.to_dict(),totals.to_dict()


def heat_hits(view, axes, coords, lookup):
    hits = []
    for ax, summary, group, (values,totals) in zip(axes, view.summaries, "AB",lookup):
        for (row, column), day in getattr(ax, "date_cells", {}).items():
            left, top = coords.data(ax, column-.5, row-.5)
            right, bottom = coords.data(ax, column+.5, row+.5)
            value = values[day]
            period = day.strftime({"日":"%Y-%m-%d","月":"%Y-%m","年":"%Y"}[view.heat_grain])
            label = f"{group} · {period}"
            cost = "账单无覆盖" if pd.isna(value) else money(value)
            detail = [] if pd.isna(value) else [[name,money(totals.get((day,name),0))]
                                               for name in summary.selection.categories]
            hits.append([[left,top,right,bottom], [label,cost], detail, group, day.strftime("%Y-%m-%d")])
    return hits


def canvas(width, height):
    figure = Figure(figsize=(width/96,height/96), layout="constrained", dpi=96)
    FigureCanvasAgg(figure)
    return figure


def plot_panels(view, width, trend_only=False):
    trend = canvas(width, 310 if width>=720 else 267)
    trend_ax = trend.add_subplot()
    draw_trend(trend_ax,view)
    if trend_only:
        return [(trend,(trend_ax,))]
    side_by_side = width>=900
    side_width = (width-22)//2 if side_by_side else width
    if view.kind == "overview":
        bar, pie = canvas(side_width,260), canvas(side_width,260)
        axes = [trend_ax,bar.add_subplot(),pie.add_subplot()]
        summary = view.summaries[0]
        categories = overview_categories(summary)
        draw_overview_bar(axes[1],categories)
        draw_overview_pie(axes[2],categories)
        return [(f,(ax,)) for f,ax in zip((trend,bar,pie),axes)]
    a,b = view.summaries
    count = len(set(a.selection.categories) | set(b.selection.categories))
    bar = canvas(width,max(218, min(count,12)*28+54))
    bar_ax = bar.add_subplot()
    draw_categories(bar_ax,a,b,view.difference)
    return [(trend,(trend_ax,)),(bar,(bar_ax,))]


def heat_panel(view,width,start=0,stop=None,max_height=18500,norm=None):
    a,b = view.summaries
    rows = [len(heat_row_labels(s,view.heat_grain)[start:stop]) for s in (a,b)]
    height = min(max_height,110+sum(max(1,n)*(13 if view.heat_grain=='日' else 23) for n in rows))
    heat = canvas(width,height)
    grid = heat.add_gridspec(2,2,width_ratios=(1,.047))
    grid.set_height_ratios([max(1,n)+2 for n in rows])
    heat_axes = (heat.add_subplot(grid[0,0]),heat.add_subplot(grid[1,0]),heat.add_subplot(grid[:,1]))
    draw_heatmaps(*heat_axes,a,b,view.heat_grain,start,stop,norm)
    return heat,heat_axes


def render_web(view, png_index=None, size=None, trend_only=False):
    width = size[0] if size else 1150
    panels = plot_panels(view,width,trend_only=trend_only or png_index==0)
    if png_index is not None:
        calendar = view.kind=="compare" and png_index>=2
        figure, axes = heat_panel(view,width,max_height=11000) if calendar else panels[png_index]
        target = BytesIO()
        if view.kind=="compare" and png_index in (2,3):
            figure.canvas.draw()
            figure.set_layout_engine("none")
            # 单组 PNG 仍用两组共用的金额色标。
            axes[1 if png_index==2 else 0].set_visible(False)
            box = Bbox.union([axes[i].get_tightbbox(figure.canvas.get_renderer())
                             for i in (png_index-2,2)])
            crop = box.transformed(figure.dpi_scale_trans.inverted()).padded(.06)
            figure.savefig(target, format="png", dpi=96, bbox_inches=crop)
        else:
            figure.savefig(target, format="png", dpi=96 if calendar else 170)
        return target.getvalue()
    charts = [render_panel(view,i,figure,axes) for i,(figure,axes) in enumerate(panels)]
    if view.kind=="compare" and not trend_only:
        lookup = [heat_details(summary,view.heat_grain) for summary in view.summaries]
        panel_width = max(320,width-278) if width>=920 else width
        figure,axes = heat_panel(view,panel_width)
        charts.append(render_panel(view,2,figure,axes,lookup))
    return charts


def render_panel(view, index, figure, axes, lookup=None):
    if index!=2 or view.kind=="overview":
        axes[0].set_title("",loc="left")
    figure.canvas.draw()
    figure.set_layout_engine("none")
    coords = PlotCoordinates(figure.bbox)
    ax = axes[0]
    if index==0:
        chart = {"bounds":coords.rect(ax.bbox),"line":trend_hits(view,ax,coords)}
        chart["navigation"] = [
            [coords.data(ax,left,0)[0],coords.data(ax,right,0)[0],
             [[span[0].strftime("%Y-%m-%d"),span[1].strftime("%Y-%m-%d")] if span else None
              for span in spans],label.replace(chr(10)," / ")]
            for left,right,spans,label in ax.trend_navigation
        ]
    elif index==1:
        chart = {"rects":bar_hits(view,ax,coords)}
    elif view.kind=="overview":
        chart = {"pie":pie_hits(ax,coords)}
    else:
        chart = {"heat":heat_hits(view,axes[:2],coords,lookup)}
    target = BytesIO()
    figure.savefig(target,format="svg")
    chart["svg"] = "<svg"+target.getvalue().decode().split("<svg",1)[1]
    chart["size"] = [round(x) for x in figure.bbox.size]
    return chart
