"""Matplotlib 图表。桌面和导出都使用同一套绘图函数。"""
from dataclasses import dataclass
from bisect import bisect_right

from matplotlib.colors import ListedColormap, Normalize
import numpy as np
import pandas as pd

from ledger import trend_series

A, B = "#2850bb", "#a64725"
INK, SOFT = "#20232d", "#5e6473"
PANEL, PAPER, RULE = "#ffffff", "#ffffff", "#e5e7ee"

COLORS = (A, B, "#437f71", "#755997", "#64788d", "#b88224", "#227e9b", "#98608a", "#7d7954")


def axis(ax, title, xlabel=None, ylabel=None):
    ax.set_facecolor(PANEL)
    ax.set_title(title, loc="left", color=INK, fontweight="bold", fontsize=12, pad=8)
    ax.set(xlabel=xlabel or "", ylabel=ylabel or "")
    ax.tick_params(colors=SOFT, labelsize=9, length=0)
    ax.xaxis.label.set_color(SOFT)
    ax.yaxis.label.set_color(SOFT)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_axisbelow(True)


def empty(ax, text="所选范围没有可分析的记录"):
    ax.set_xticks([])
    ax.set_yticks([])
    ax.text(.5, .5, text, transform=ax.transAxes, ha="center", va="center", color=SOFT)


def money(value):
    return "—" if value is None else f"¥{value / 100:,.2f}"


def warning(summary):
    missing = summary.requested_days - summary.days
    return f"{missing} 天超出覆盖范围" if missing else ""


@dataclass(frozen=True)
class View:
    # 导出读取上次实际绘出的快照，而不是未按「应用」的控件内容。
    kind: str
    summaries: tuple
    account_label: str
    coverage_label: str
    grain: str = "日"
    difference: bool = False
    heat_grain: str = "日"
    trend_kind: str = "period"
    trend_ranges: tuple | None = None


def snapshot_lines(view):
    lines = [f"数据：{view.account_label}", view.coverage_label]
    for i, summary in enumerate(view.summaries):
        f = summary.selection
        label = "AB"[i] if view.kind == "compare" else "总览"
        lines.append(f"{label}  {f.start} 至 {f.end}  |  共 {summary.requested_days} 天，有数据覆盖 {summary.days} 天")
        categories = "、".join(f.categories)
        import textwrap
        lines.extend(textwrap.wrap("类别：" + categories, width=27, break_long_words=True))
        lines.append(f"总额 {money(summary.total if summary.days else None)}  |  日均 {money(summary.average)}  |  {summary.count} 笔")
        if warning(summary):
            lines.append(warning(summary) + "，未进入日均分母。")
    if view.kind == "compare":
        a, b = view.summaries
        lines.append(f"日均差额 A－B：{money(a.average-b.average) if a.days and b.days else '—'}")
        if a.days and b.days:
            lines.append(f"覆盖内总额差 A－B：{money(a.total-b.total)}")
    return lines


def trend_groups(summary,grain,span):
    if span is None:
        return
    values = summary.daily.loc[str(span[0]):str(span[1])]
    days = values.index
    if grain=="年":
        keys = days.year
    elif grain=="月":
        keys = days.to_period("M")
    elif grain=="周":
        # 每月从 1 日分组，末段在月底或筛选终点结束。
        keys = days.normalize() - pd.to_timedelta((days.day-1)%7,unit="D")
    else:
        keys = days
    yield from (bucket for _,bucket in values.groupby(keys,sort=False))


def trend_buckets(summary, grain, span, cumulative):
    if span is None:
        return []
    if grain=="日":
        values = summary.daily.loc[str(span[0]):str(span[1])]
        if cumulative:
            values = values.fillna(0).cumsum().where(values.notna())
        return [(day,day,amount) for day,amount in values.items()]
    result = []
    running = 0
    for bucket in trend_groups(summary,grain,span):
        amount = bucket.sum(min_count=1)
        if pd.notna(amount):
            running += int(amount)
            amount = running if cumulative else int(amount)
        result.append((bucket.index[0],bucket.index[-1],amount))
    return result


def trend_navigation(view,spans,series):
    # 横轴的点击区间取决于当前日期范围，折线独立按用户选择的粒度汇总。
    for level in ("年","月","周"):
        groups = [[(bucket.index[0],bucket.index[-1]) for bucket in trend_groups(s,level,span)]
                  for s,span in zip(view.summaries,spans)]
        count = max(map(len,groups),default=0)
        if count>1:
            break
    else:
        return []
    reference = max(range(len(groups)),key=lambda i:(len(groups[i]),len(series[i])))
    plotted = series[reference]
    starts = [first for first,_,_ in plotted]
    next_day = pd.Timedelta(days=1)

    def position(day):
        i = max(0,min(len(plotted)-1,bisect_right(starts,day)-1))
        first,last,_ = plotted[i]
        return i-.5+(day-first)/(last-first+next_day)

    rows = []
    extent = max(map(len,series))-.5
    for i,(first,last) in enumerate(groups[reference]):
        intervals = [part[i] if i<len(part) else None for part in groups]
        labels = []
        for part in intervals:
            if part is None:
                labels.append("—")
                continue
            begin,end = part
            label = begin.strftime({"年":"%Y","月":"%Y-%m","周":"%m/%d"}[level])
            labels.append(label+"–"+end.strftime("%d") if level=="周" and begin!=end else label)
        left = position(first)
        right = extent if i==count-1 else position(last+next_day)
        visible = labels[0] if len(set(labels))==1 else chr(10).join(labels)
        rows.append((left,right,intervals,visible))
    return rows


def draw_trend(ax,view):
    cumulative = view.kind=="compare" and view.trend_kind=="cumulative"
    axis(ax,"累计支出" if cumulative else "支出趋势","","元")
    spans = view.trend_ranges or tuple((s.selection.start,s.selection.end) for s in view.summaries)
    series = [trend_buckets(summary,view.grain,span,cumulative)
              for summary,span in zip(view.summaries,spans)]
    ax.trend_buckets = series
    ax.trend_navigation = navigation = trend_navigation(view,spans,series)
    count = max(map(len,series),default=0)
    for i,buckets in enumerate(series):
        valid = [bool(pd.notna(amount)) for _,_,amount in buckets]
        if not any(valid):
            continue
        # 断线之间的单点（包括 0 元）需要标记，长而连续的折线不铺满圆点。
        adjacent = [False,*valid,False]
        markers = [j for j,covered in enumerate(valid)
                   if covered and ((i==0 and len(buckets)<=32) or
                                   not (adjacent[j] or adjacent[j+2]))]
        ax.plot(range(len(buckets)),[amount/100 if pd.notna(amount) else np.nan for _,_,amount in buckets],
                color=(A,B)[i],lw=1.55 if i==0 else 1.25,linestyle="-" if i==0 else (0,(4,3)),
                label="AB"[i],marker="o" if markers else None,markevery=markers,markersize=3.8)
    if not ax.lines:
        empty(ax,"所选区间没有覆盖数据")
    else:
        if view.kind=="compare":
            ax.legend(loc="upper left",frameon=False,ncols=2)
        ax.grid(axis="y",color=RULE)
        ax.set_ylim(bottom=0)
    if navigation:
        visible = np.unique(np.linspace(0,len(navigation)-1,min(12,len(navigation)),dtype=int))
        ax.set_xticks([(navigation[i][0]+navigation[i][1])/2 for i in visible],
                     [navigation[i][3] for i in visible])
        ax.set_xlim(-.55,count-.45)
    elif count:
        actual = np.unique(np.linspace(0,count-1,min(count,12 if count<=12 else 8),dtype=int))
        def tick(i):
            labels = []
            for buckets in series:
                if i>=len(buckets):
                    labels.append("—")
                    continue
                first,last,_ = buckets[i]
                multi_year = buckets[0][0].year!=buckets[-1][1].year
                date_mask = "%Y-%m-%d" if multi_year else "%m/%d"
                masks = {"年":"%Y","月":"%Y-%m","周":date_mask,"日":date_mask}
                label = first.strftime(masks[view.grain])
                if view.grain=="周" and first!=last:
                    label += "–"+last.strftime("%d")
                labels.append(label)
            return labels[0] if len(set(labels))==1 else "\n".join(labels)
        ax.set_xticks(actual,[tick(i) for i in actual])
        ax.set_xlim(-.55,count-.45)


def overview_categories(summary):
    return summary.by_category[summary.by_category.gt(0)].sort_values(ascending=False)


def draw_overview_bar(bar, categories):
    axis(bar, "各类别支出", "元")
    if categories.empty:
        empty(bar)
        return
    values = categories / 100
    labels = [short(name) for name in values.index]
    bars = bar.barh(labels, values, color=COLORS[:len(values)], height=.55)
    bar.hover_categories = tuple(values.index)
    bar.hover_amounts = tuple(categories)
    bar.invert_yaxis()
    bar.margins(x=.20)
    bar.bar_label(bars, fmt="%g", padding=4, fontsize=8)
    bar.grid(axis="x", color=RULE)


def draw_overview_pie(pie, categories):
    axis(pie, "消费构成")
    if categories.empty:
        empty(pie)
        return
    values = categories / 100
    labels = [short(name) for name in values.index]
    wedges, _ = pie.pie(values, colors=COLORS[:len(values)], startangle=90,
                        wedgeprops={"width": .55, "edgecolor": PANEL})
    pie.hover_amounts = tuple(categories.items())
    pie.legend(wedges, [f"{name}  {n/values.sum():.0%}" for name,n in zip(labels,values)],
               loc="center left", bbox_to_anchor=(.91,.5), frameon=False, fontsize=9)


def short(name):
    return name if len(name) <= 10 else name[:9] + "…"


def heat_periods(summary, grain):
    return trend_series(summary,grain)


def heat_row_labels(summary, grain):
    dates = heat_periods(summary,grain).index
    if grain=="日":
        return dates.strftime("%Y-%m").unique()
    return np.unique(dates.year if grain=="月" else dates.year//10*10)


def heat_layout(summary, grain, start=0, stop=None):
    values = heat_periods(summary,grain)
    labels = heat_row_labels(summary,grain)[start:stop]
    positions = {label:i for i,label in enumerate(labels)}
    width = {"日":31,"月":12,"年":10}[grain]
    grid = np.full((max(1,len(labels)),width),np.nan)
    dates = {}
    if not len(labels):
        return labels,grid,dates
    if grain=="日":
        first = pd.Period(labels[0],freq="M")
        last = pd.Period(labels[-1],freq="M")
        values = values.loc[first.start_time:last.end_time]
    else:
        end = labels[-1]+(9 if grain=="年" else 0)
        values = values.loc[str(labels[0]):str(end)]
    for stamp,cents in values.items():
        if grain=="日":
            row,column = stamp.strftime("%Y-%m"),stamp.day-1
        elif grain=="月":
            row,column = stamp.year,stamp.month-1
        else:
            row,column = stamp.year//10*10,stamp.year%10
        if row in positions:
            key = (positions[row],column)
            dates[key] = stamp
            if pd.notna(cents):
                grid[key] = cents/100
    return labels,grid,dates


def heat_norm(a,b,grain):
    maximum = max((float(heat_periods(s,grain).max())/100 for s in (a,b) if s.days),default=0)
    return Normalize(0,max(1,maximum))


def draw_heatmaps(heat_a, heat_b, color_axis, a, b, grain, start=0, stop=None, norm=None):
    cmap = ListedColormap(("#d5e2fd","#bacdf9","#98b2f3","#7092df","#4d72c9","#3556b0","#203f91"))
    cmap.set_bad("#d8dce0")
    if norm is None:
        norm = heat_norm(a,b,grain)
    for ax, summary, label, shade in ((heat_a,a,"A",A),(heat_b,b,"B",B)):
        labels, grid, dates = heat_layout(summary,grain,start,stop)
        axis(ax, f"{label}  消费日历")
        ax.title.set_color(shade)
        ax.date_cells = dates
        if len(labels):
            # 区间外使用白底；区间内未覆盖保留灰色。色标只描述有效金额。
            outside = np.ones_like(grid)
            for cell in dates:
                outside[cell] = np.nan
            outside_cmap = ListedColormap(["#ffffff"])
            outside_cmap.set_bad((0,0,0,0))
            ax.imshow(grid, aspect="auto", cmap=cmap, norm=norm, interpolation="none")
            ax.imshow(outside, aspect="auto", cmap=outside_cmap, interpolation="none")
            # 显式零元使用最浅绿色，即使正数很小也有单独色阶。
            zero_cmap = ListedColormap(["#edf2fb"])
            zero_cmap.set_bad((0,0,0,0))
            ax.imshow(np.where(grid==0,1,np.nan), aspect="auto", cmap=zero_cmap, interpolation="none")
            ticks = [0,5,11,17,23,30] if grain=="日" else range(grid.shape[1])
            ax.set_xticks(ticks,[str(i+1 if grain!="年" else i) for i in ticks])
            ax.set_yticks(range(len(labels)),[str(label) for label in labels])
            ax.tick_params(labelsize=8)
        else:
            empty(ax, "该组在此段没有日期")
    from matplotlib.cm import ScalarMappable
    scale = color_axis.figure.colorbar(ScalarMappable(norm=norm,cmap=cmap), cax=color_axis)
    scale.set_label("元", color=SOFT)
    color_axis.tick_params(labelsize=8, length=0, colors=SOFT)


def draw_categories(ax, a, b, difference):
    axis(ax, "类别差额 A－B" if difference else "各类别支出", "元")
    union = set(a.selection.categories) | set(b.selection.categories)
    names = sorted(union, key=lambda c: (-a.by_category.get(c,0)-b.by_category.get(c,0),c))
    shown = names[:12]
    ax.hover_categories = tuple(shown)
    y = np.arange(len(shown))
    labels = [short(c) for c in shown]
    if not difference:
        # Place missing/zero states on the category labels so they remain readable
        # when the chart is short or shows many categories.
        for i,name in enumerate(shown):
            states = []
            for summary,group in ((a,"A"),(b,"B")):
                if name not in summary.by_category:
                    states.append(f"{group} 未纳入")
                elif not summary.days:
                    states.append(f"{group} 无覆盖")
                elif not summary.by_category[name]:
                    states.append(f"{group} 为 0")
            if states:
                labels[i] += "  [" + "、".join(states) + "]"
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.grid(axis="x", color=RULE)
    if difference and a.days and b.days:
        values = [(a.by_category[c]-b.by_category[c])/100 for c in shown]
        ax.barh(y, values, height=.53, color=[A if n>=0 else B for n in values])
        ax.axvline(0, color=SOFT, lw=.8)
    else:
        for summary, shift, color, label in ((a,-.17,A,"A"),(b,.17,B,"B")):
            values = [summary.by_category[c]/100 if summary.days and c in summary.by_category
                      else np.nan for c in shown]
            ax.barh(y+shift, values, height=.29, color=color, label=label)
        ax.legend(loc="lower right", frameon=False, ncols=2, fontsize=8)
        ax.set_xlim(left=0)
    if len(names)>len(shown):
        ax.set_xlabel(f"元  ·  显示金额最高的 {len(shown)} 类")


def render(figure, view):
    figure.clear()
    figure.set_facecolor(PAPER)
    if view.kind == "overview":
        grid=figure.add_gridspec(2,2, height_ratios=(1.05,1))
        axes=(figure.add_subplot(grid[0,:]),figure.add_subplot(grid[1,0]),figure.add_subplot(grid[1,1]))
        summary = view.summaries[0]
        categories = overview_categories(summary)
        draw_trend(axes[0],view)
        draw_overview_bar(axes[1], categories)
        draw_overview_pie(axes[2], categories)
        return axes
    axes=tuple(figure.subplots(2,1))
    a, b = view.summaries
    draw_trend(axes[0],view)
    draw_categories(axes[1],a,b,view.difference)
    return axes
