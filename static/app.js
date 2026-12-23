"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const filters = $("#filters"), visuals = $("#visuals"), calendar = $("#calendar");
const svgNS = "http://www.w3.org/2000/svg";
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
let account, page = "overview", choices, grain = "日", difference = false, heatGrain = "日", trendKind = "period";
let popup, timer, revision = 0, applied, busy = false, transferring = false;
let fixed, fixedDetail, analysisRequest, resultMotion;
let drillPath = [], appliedDrillPath = [];
const pendingDates = new Map();

function rootGrain(ranges = choices[page]) {
  if (ranges.some(({start,end})=>start.slice(0,4)!==end.slice(0,4))) return "年";
  if (ranges.some(({start,end})=>start.slice(0,7)!==end.slice(0,7))) return "月";
  return "日";
}

function drawTrendPath() {
  $("#grain").value = grain;
  const nav = $("#trend-path");
  nav.hidden = !drillPath.length;
  if (nav.hidden) return;
  const labels = ["全部区间",...drillPath.map(item=>item.label)];
  nav.replaceChildren(...labels.map((label,index)=>{
    if (index===labels.length-1) return element("span",label);
    return button(label,()=>{
      drillPath = drillPath.slice(0,index);
      schedule(0,true);
    },"path-link");
  }));
}

function openTrendBucket(spans,label) {
  if (busy) return;
  drillPath.push({spans,label});
  schedule(0,true);
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action, className = "action") {
  const node = element("button", text, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

async function api(path, body, raw = false) {
  const options = body ? {method: "POST", ...body} : {};
  const response = await fetch(path, options);
  if (!response.ok) {
    const result = await response.json();
    throw new Error(result.error);
  }
  return raw ? response : response.json();
}

function post(data) {
  return {body: JSON.stringify(data), headers: {"Content-Type":"application/json"}};
}

function notice(text = "", error = false) {
  const node = $("#notice");
  node.textContent = text;
  node.classList.toggle("error", error);
}

function syncExport() {
  for (const control of $$("#pdf,[data-png]")) {
    control.disabled = !applied || busy || transferring;
  }
}

function remember() {
  try {
    sessionStorage.setItem("ledger-view", JSON.stringify({id:account.id,page,choices,grain,difference,heatGrain,trendKind}));
  } catch {}
}

function setAccount(next, saved) {
  account = next;
  fixed = fixedDetail = null;
  applied = null;
  const fullRange = () => ({start:next.first,end:next.last,categories:[...next.categories]});
  choices = {overview:[fullRange()],compare:[fullRange(),fullRange()]};
  grain = rootGrain();
  difference = false;
  heatGrain = "日";
  trendKind = "period";
  if (saved?.id === next.id) {
    ({page,choices,grain,difference,heatGrain="日",trendKind="period"} = saved);
  }
  $("#empty-state").hidden = true;
  $("#workspace").hidden = false;
  $("#source-name").textContent = next.label;
  $("#source-counts").textContent = "读取 "+next.read.toLocaleString()+"，保留 "+
    next.kept.toLocaleString()+"，过滤 "+next.rejected.toLocaleString()+" 条";
  $("#coverage").textContent = next.coverage+"："+next.first+" 至 "+next.last;
  showPage();
}

function showPage() {
  closeCalendar(false);
  pendingDates.clear();
  applied = null;
  for (const item of $$("[data-page]")) {
    if (item.dataset.page === page) item.setAttribute("aria-current","page");
    else item.removeAttribute("aria-current");
  }
  const compare = page === "compare";
  $("#trend-title").textContent = compare ? (trendKind==="cumulative" ? "累计支出" : "分段支出") : "支出趋势";
  $("#trend-kind-label").hidden = !compare;
  $("#trend-kind").value = trendKind;
  $("#heat-grain").value = heatGrain;
  $("#heat-detail-title").textContent = {"日":"当日明细","月":"当月明细","年":"当年明细"}[heatGrain];
  $("#delta").hidden = $("#mode-label").hidden = $("#heat-panel").hidden = !compare;
  $("#structure-panel").hidden = compare;
  drillPath = [];
  drawTrendPath();
  $("#delta").replaceChildren();
  $$(".plot",visuals).forEach(plot => {
    plot.replaceChildren();
    plot.style.removeProperty("aspect-ratio");
  });
  $("#heat-plot").replaceChildren();
  renderFixedDetail();
  visuals.className = "visuals "+page;
  drawFilters();
  schedule(0);
}

function drawFilters() {
  filters.className = "filters "+page;
  filters.replaceChildren();
  choices[page].forEach((item, index) => {
    const box = $("#filter-template").content.firstElementChild.cloneNode(true);
    if (index === 1) box.classList.add("b");
    $("h2",box).textContent = page === "overview" ? "统计区间" : "AB"[index]+" 组";
    const range = $(".range",box);
    range.textContent = item.start+"  ～  "+item.end;
    range.addEventListener("click", () => {
      if (popup?.anchor === range) {
        closeCalendar();
        return;
      }
      showCalendar(range,item,(start,end) => {
        pendingDates.set(index,{start,end});
        schedule();
      });
    });
    const row = $(".categories",box);
    for (const name of account.categories) {
      const chip = button(name, () => {
        const chosen = item.categories.includes(name);
        if (chosen && item.categories.length === 1) {
          notice("请至少保留一个类别。",true);
          return;
        }
        item.categories = chosen ? item.categories.filter(c=>c!==name) : [...item.categories,name];
        chip.setAttribute("aria-pressed",String(!chosen));
        schedule();
      },"u019-chip");
      const check = element("i");
      check.setAttribute("aria-hidden","true");
      check.append(shape("svg",{viewBox:"0 0 16 16"}));
      check.firstChild.append(shape("path",{d:"M3.5 8.4l3 3 6-6.4"}));
      chip.prepend(check);
      chip.setAttribute("aria-pressed",String(item.categories.includes(name)));
      row.append(chip);
    }
    filters.append(box);
  });
}

function updateMetrics(result) {
  const pair = (label,value,main=false) => {
    const node = element("div",undefined,"metric"+(main?" metric-main":""));
    node.append(element("span",label),element("b",value));
    return node;
  };
  result.summaries.forEach((s,i) => {
    const metrics = $$(".metrics",filters)[i];
    metrics.replaceChildren(pair("区间支出",s.total,true),pair("日均",s.average),
      pair("笔数",s.count.toLocaleString()),pair(s.covered===s.days?"天数":"覆盖天数",
      s.covered===s.days ? s.days.toLocaleString() : s.covered+"/"+s.days));
  });
  if (page === "compare") {
    const exp = result.delta;
    const line = (label,value) => {
      const node = element("div",undefined,"delta-item");
      node.append(element("span",label),element("b",value||"—"));
      return node;
    };
    $("#delta").replaceChildren(line("区间支出差（A−B）",exp?.total),
      line("日均差（A−B）",exp?.average));
  }
}

function schedule(delay = 110, trendOnly=false) {
  clearTimeout(timer);
  analysisRequest?.abort();
  const id = ++revision;
  busy = true;
  syncExport();
  notice("正在更新图表…");
  timer = setTimeout(() => refresh(id,trendOnly),delay);
}

async function refresh(id, trendOnly) {
  const request = new AbortController();
  analysisRequest = request;
  const requestedFixed = fixed;
  const datesChanged = pendingDates.size>0;
  const selected = choices[page].map((item,index)=>({...item,...pendingDates.get(index)}));
  const snapshot = {account:account.id,page,filters:structuredClone(selected),
    grain:datesChanged ? rootGrain(selected) : grain,difference,heatGrain,trendKind,
    width:visuals.clientWidth-22,trendRanges:datesChanged ? undefined : drillPath.at(-1)?.spans};
  try {
    trendOnly = trendOnly && applied && ["account","page","filters","grain","difference","heatGrain","width"]
      .every(key=>JSON.stringify(applied[key])===JSON.stringify(snapshot[key]));
    const result = await api("/api/analyze",{...post({...snapshot,fixed:trendOnly?null:fixed,trendOnly:!!trendOnly}),signal:request.signal});
    if (id !== revision) return;
    if (datesChanged) {
      for (const [index,dates] of pendingDates) {
        Object.assign(choices[page][index],dates);
        $$(".range",filters)[index].textContent = dates.start+"  ～  "+dates.end;
      }
      pendingDates.clear();
      drillPath = [];
      grain = snapshot.grain;
    }
    difference = result.difference;
    applied = {...snapshot,difference};
    appliedDrillPath = [...drillPath];
    if (!trendOnly && page==="compare" && fixed===requestedFixed) {
      fixedDetail = result.fixed;
      if (!fixedDetail) fixed = null;
    }
    remember();
    updateMetrics(result);
    drawPlots(result,trendOnly);
    const missing = result.summaries.some(s=>s.covered<s.days);
    notice(missing ? "覆盖外日期未计入日均。" : "");
  } catch (error) {
    if (id !== revision) return;
    pendingDates.clear();
    if (applied) {
      // 恢复同批请求中尚未生效的控件输入，保留原图表和导出条件。
      applied.filters.forEach(({start,end,categories},index)=>{
        Object.assign(choices[page][index],{start,end,categories:[...categories]});
        const box = filters.children[index];
        $$(".categories button",box).forEach(chip=>{
          chip.setAttribute("aria-pressed",String(categories.includes(chip.textContent)));
        });
      });
      ({grain,difference,heatGrain,trendKind} = applied);
      drillPath = [...appliedDrillPath];
      drawTrendPath();
      $("#mode").checked = difference;
      $("#heat-grain").value = heatGrain;
      $("#trend-kind").value = trendKind;
    }
    notice("图表未更新。"+error.message,true);
  } finally {
    if (id === revision) {
      busy = false;
      syncExport();
    }
  }
}

function drawPlots(result,trendOnly) {
  $("#mode").checked = difference;
  $("#mode").disabled = !result.allowsDifference;
  $("#mode-label").hidden = page!=="compare" || !result.allowsDifference;
  $("#trend-title").textContent = page==="compare" && trendKind==="cumulative" ? "累计支出" : "支出趋势";
  drawTrendPath();
  if (!trendOnly) $("#heat-plot").replaceChildren();
  result.charts.forEach((chart,index) => {
    const plots = ["#trend-plot","#category-plot","#structure-plot"];
    const heatChart = index>=2 && page==="compare";
    const plot = heatChart ? element("div",undefined,"plot heat-chunk") : $(plots[index]);
    plot.style.aspectRatio = chart.size.join("/");
    if (heatChart) $("#heat-plot").append(plot);
    showPlot(plot,chart,heatChart ? "A/B 消费日历热力图" :
      ["日期与支出趋势图","各类别支出条形图","消费构成环形图"][index]);
  });
  renderFixedDetail();
  resultMotion?.cancel();
  if (!trendOnly && !reducedMotion.matches) {
    resultMotion = $("#trend-plot").animate([{opacity:.64},{opacity:1}],
      {duration:155,easing:"cubic-bezier(.2,.8,.2,1)"});
  }
}

function showPlot(plot,chart,label) {
  const image = element("img");
  image.alt = label;
  image.draggable = false;
  image.src = "data:image/svg+xml;charset=utf-8,"+encodeURIComponent(chart.svg);
  plot.replaceChildren(image);
  attachPlot(plot,chart);
}

function heatKey(group,day) {
  return group+" "+day;
}

function renderFixedDetail() {
  const detail = $("#heat-detail");
  $("#clear-day").hidden = !fixedDetail;
  if (!fixedDetail) {
    detail.textContent = "点选一个格子查看分类支出。";
    return;
  }
  const {group,label:period,total,rows} = fixedDetail;
  detail.style.setProperty("--group",group==="A" ? "var(--a)" : "var(--b)");
  const label = element("b",group+" 组 · "+period,"detail-date");
  const list = element("dl",undefined,"detail-rows");
  for (const [name,value] of rows) {
    const item = element("div");
    item.append(element("dt",name),element("dd",value));
    list.append(item);
  }
  detail.replaceChildren(label,element("strong",total,"detail-total"));
  if (rows.length) detail.append(list);
}
function shape(tag, attributes) {
  const node = document.createElementNS(svgNS,tag);
  for (const [key,value] of Object.entries(attributes)) node.setAttribute(key,value);
  return node;
}

function inside(bounds,x,y) {
  return bounds && x>=bounds[0] && x<=bounds[2] && y>=bounds[1] && y<=bounds[3];
}

function nearest(points,x) {
  let low=0, high=points.length-1;
  while (low<high) {
    const mid = Math.floor((low+high)/2);
    if (x>points[mid][0]) low=mid+1;
    else high=mid;
  }
  return low && x-points[low-1][0] < points[low][0]-x ? points[low-1] : points[low];
}

function pieTarget(sector,x,y) {
  const [cx,cy,rx,ry,start,end] = sector;
  const nx=(x-cx)/rx, ny=(cy-y)/ry, radius=Math.hypot(nx,ny);
  const angle=(Math.atan2(ny,nx)*180/Math.PI-start+720)%360;
  return radius>=.45 && radius<=1 && angle<=end-start;
}

function pieShade(sector) {
  const [cx,cy,rx,ry,start,end] = sector;
  const arc = (angle,r) => {
    const rad=angle*Math.PI/180;
    return [cx+rx*r*Math.cos(rad),cy-ry*r*Math.sin(rad)].join(" ");
  };
  const endAngle = Math.min(end,start+359.99);
  const large = endAngle-start>180 ? 1 : 0;
  return shape("path",{d:"M "+arc(start,1)+" A "+rx+" "+ry+" 0 "+large+" 0 "+arc(endAngle,1)+
    " L "+arc(endAngle,.45)+" A "+rx*.45+" "+ry*.45+" 0 "+large+" 1 "+arc(start,.45)+" Z",
    fill:"#ffffff", "fill-opacity":.24, stroke:"#244739", "vector-effect":"non-scaling-stroke","stroke-width":1.2});
}

function shade(rect, selected = false) {
  const [left,top,right,bottom] = rect;
  return shape("rect",{x:left,y:top,width:right-left,height:bottom-top,fill:"#244739",
    "fill-opacity":selected ? .06 : .13,stroke:selected ? "#244739" : "none",
    "vector-effect":"non-scaling-stroke","stroke-width":2});
}

function attachPlot(plot,chart) {
  const overlay = shape("svg",{viewBox:"0 0 100 100",preserveAspectRatio:"none",
    class:chart.heat?"overlay heat":"overlay","aria-hidden":"true"});
  const marks = shape("g",{});
  overlay.append(marks);
  const tip = element("div",undefined,"tooltip");
  tip.hidden = true;
  plot.append(overlay,tip);
  const position = event => {
    const box = overlay.getBoundingClientRect();
    return [(event.clientX-box.left)/box.width*100,(event.clientY-box.top)/box.height*100,box];
  };
  if (chart.heat) attachHeatGrid(plot,chart.heat);
  if (chart.navigation?.length) {
    overlay.classList.add("drillable");
    overlay.removeAttribute("aria-hidden");
    marks.setAttribute("aria-hidden","true");
    const [,top,,bottom] = chart.bounds;
    for (const [left,right,spans,label] of chart.navigation) {
      const segment = shape("rect",{x:left,y:bottom,width:right-left,height:100-bottom,
        class:"trend-segment",tabindex:0,role:"button","aria-label":"查看 "+label});
      segment.addEventListener("click",event=>{
        event.stopPropagation();
        openTrendBucket(spans,label);
      });
      segment.addEventListener("keydown",event=>{
        if (event.key==="Enter" || event.key===" ") {
          event.preventDefault();
          openTrendBucket(spans,label);
        }
      });
      overlay.insertBefore(segment,marks);
    }
    overlay.addEventListener("click",event=>{
      const [x,y] = position(event);
      const segment = chart.navigation.find(([left,right])=>x>=left && x<=right);
      if (segment && y>=top) openTrendBucket(segment[2],segment[3]);
    });
  }
  plot.onpointermove = event => {
    let [x,y,box] = position(event);
    let lines;
    marks.replaceChildren();
    if (chart.line?.length && inside(chart.bounds,x,y)) {
      const [snap,dots,text] = nearest(chart.line,x);
      const [,top,,bottom] = chart.bounds;
      x = snap;
      marks.append(shape("line",{x1:x,x2:x,y1:top,y2:bottom,stroke:"#54675a",
        "vector-effect":"non-scaling-stroke","stroke-width":1,"stroke-dasharray":"4 4"}));
      for (const [i,[dy,color]] of dots.entries()) {
        if (dy<top || dy>bottom) continue;
        const radius = i===0 ? 480 : 340;
        marks.append(shape("ellipse",{cx:x,cy:dy,rx:radius/box.width,ry:radius/box.height,
          fill:color,stroke:"white","vector-effect":"non-scaling-stroke"}));
      }
      lines = text;
    } else if ((chart.rects || []).concat(chart.heat || []).some(([bounds])=>inside(bounds,x,y))) {
      const item = (chart.rects || []).concat(chart.heat || []).find(([bounds])=>inside(bounds,x,y));
      if (item) {
        marks.append(shade(item[0]));
        lines = item[1];
      }
    } else if (chart.pie) {
      const item = chart.pie.find(([sector])=>pieTarget(sector,x,y));
      if (item) {
        marks.append(pieShade(item[0]));
        lines = item[1];
      }
    }
    tip.hidden = !lines;
    if (!lines) return;
    tip.textContent = lines.join("\n");
    const left = box.width*x/100, top = box.height*y/100;
    tip.style.left = Math.max(2,Math.min(left+13,box.width-tip.offsetWidth-2))+"px";
    tip.style.top = Math.max(0, top-tip.offsetHeight-9)+"px";
  };
  plot.onpointerleave = () => {
    tip.hidden = true;
    marks.replaceChildren();
  };
}

function attachHeatGrid(plot, cells) {
  const grid = element("div",undefined,"heat-grid");
  grid.setAttribute("role","group");
  grid.setAttribute("aria-label","每日消费。用方向键移动，按回车固定明细");
  const choices = [];
  for (const [[left,top,right,bottom], [label,total], rows, group, day] of cells) {
    const key = heatKey(group,day);
    const cell = button("",() => {
      if (busy) return;
      fixed = {group,day};
      fixedDetail = {group,day,label:label.split(" · ")[1],total,rows};
      syncHeatSelection();
      renderFixedDetail();
    },"heat-cell");
    cell.dataset.key = key;
    cell.setAttribute("aria-pressed",String(key===heatKey(fixed?.group,fixed?.day)));
    cell.setAttribute("aria-label",label+" "+total);
    Object.assign(cell.style,{left:left+"%",top:top+"%",width:(right-left)+"%",height:(bottom-top)+"%"});
    cell.tabIndex = -1;
    choices.push({cell,group,day,top,left});
    grid.append(cell);
  }
  const entry = choices.find(({cell}) => cell.dataset.key===heatKey(fixed?.group,fixed?.day)) || choices[0];
  if (entry) entry.cell.tabIndex = 0;
  grid.addEventListener("focusin",event => {
    if (!event.target.matches(".heat-cell")) return;
    for (const {cell} of choices) cell.tabIndex = cell===event.target ? 0 : -1;
  });
  grid.addEventListener("keydown",event => {
    const index = choices.findIndex(({cell}) => cell===event.target);
    if (index<0) return;
    const current = choices[index];
    let next;
    if (event.key==="ArrowRight") next = choices[index+1];
    if (event.key==="ArrowLeft") next = choices[index-1];
    if (event.key==="ArrowUp" || event.key==="ArrowDown") {
      const direction = event.key==="ArrowDown" ? 1 : -1;
      const candidates = choices.filter(item => (item.top-current.top)*direction>.01);
      candidates.sort((a,b) => Math.abs(a.top-current.top)-Math.abs(b.top-current.top) ||
        Math.abs(a.left-current.left)-Math.abs(b.left-current.left));
      next = candidates[0];
    }
    if (next) {
      event.preventDefault();
      next.cell.focus();
    }
  });
  plot.append(grid);
}

function syncHeatSelection() {
  for (const cell of $$(".heat-cell")) {
    cell.setAttribute("aria-pressed",String(cell.dataset.key===heatKey(fixed?.group,fixed?.day)));
  }
}

function iso(year,month,day) {
  return [String(year),String(month+1).padStart(2,"0"),String(day).padStart(2,"0")].join("-");
}

function showCalendar(anchor,item,change) {
  closeCalendar(false);
  const [year,month] = item.start.split("-").map(Number);
  popup = {anchor,item,change,year,month:month-1,start:null,hover:null};
  anchor.setAttribute("aria-expanded","true");
  calendar.hidden = false;
  drawCalendar();
  $("[data-edge]",calendar)?.focus({preventScroll:true});
}

function closeCalendar(focus = true) {
  if (!popup) return;
  const anchor = popup.anchor;
  calendar.hidden = true;
  popup = null;
  anchor.setAttribute("aria-expanded","false");
  if (focus) anchor.focus({preventScroll:true});
}

function positionCalendar() {
  if (!popup) return;
  const box = popup.anchor.getBoundingClientRect();
  calendar.style.left = Math.max(8,Math.min(box.left,window.innerWidth-calendar.offsetWidth-8))+"px";
  const below = box.bottom+7, above = box.top-calendar.offsetHeight-7;
  calendar.style.top = Math.max(8,below+calendar.offsetHeight<=window.innerHeight ? below : above)+"px";
}

function calendarMove(year,month,focus) {
  const date = new Date(year,month,1);
  if (date.getFullYear()<1900 || date.getFullYear()>2100) return;
  popup.year = date.getFullYear();
  popup.month = date.getMonth();
  popup.hover = null;
  drawCalendar();
  if (focus) $(focus,calendar)?.focus({preventScroll:true});
}

function markDates() {
  if (!popup) return;
  const {item,start,hover} = popup;
  const picks = start ? [start,hover || start] : [item.start,item.end];
  const [from,to] = picks.sort();
  for (const day of $$("[data-date]",calendar)) {
    const date = day.dataset.date;
    day.toggleAttribute("data-range",date>=from && date<=to);
    day.toggleAttribute("data-edge",date===from || date===to);
  }
  $(".cal-hint",calendar).textContent = start
    ? from+" 至 "+to+" · 点选结束日确认" : "选开始日，再选结束日。可用月份按钮跨月。";
}

function drawCalendar() {
  const {year,month} = popup;
  const caption = element("div","选择日期区间","cal-caption");
  const dismiss = button("×",()=>closeCalendar(),"");
  dismiss.setAttribute("aria-label","关闭日历");
  caption.append(dismiss);
  const body = element("div",undefined,"cal-body");
  const top = element("div",undefined,"cal-top");
  const prevYear = button("« 年",()=>calendarMove(year-1,month,".cal-prev-year"),"cal-prev-year");
  const back = button("‹ 月",()=>calendarMove(year,month-1,".cal-back"),"cal-back");
  back.setAttribute("aria-label","上一个月");
  const next = button("月 ›",()=>calendarMove(year,month+1,".cal-next"),"cal-next");
  next.setAttribute("aria-label","下一个月");
  const nextYear = button("年 »",()=>calendarMove(year+1,month,".cal-next-year"),"cal-next-year");
  top.append(prevYear,back,element("h3",year+" 年 "+(month+1)+" 月"),next,nextYear);
  const days = element("div",undefined,"days");
  const date = new Date(year,month,1);
    const startOffset = (date.getDay()+6)%7;
    for (const day of "一二三四五六日") days.append(element("span",day));
    for (let i=0;i<startOffset;i++) days.append(element("span",undefined,"blank"));
    for (let i=1;i<=new Date(year,month+1,0).getDate();i++) {
      const value = iso(year,month,i);
      const day = button(i,() => {
        if (!popup.start) {
          popup.start = popup.hover = value;
          markDates();
          return;
        }
        commitDates(popup.start,value);
      },"");
      day.dataset.date = value;
      day.setAttribute("aria-label",value);
      const preview = () => {
        if (!popup?.start) return;
        popup.hover = value;
        markDates();
      };
      day.addEventListener("pointerenter",preview);
      day.addEventListener("focus",preview);
      days.append(day);
    }
  while (days.children.length%7) days.append(element("span",undefined,"blank"));
  const actions = element("div",undefined,"cal-actions");
  actions.append(button("整月",()=>commitDates(iso(year,month,1),iso(year,month,new Date(year,month+1,0).getDate()))),
    button("整年",()=>commitDates(iso(year,0,1),iso(year,11,31))),button("取消",()=>closeCalendar()));
  body.append(top,days,element("span",undefined,"cal-hint"),actions);
  calendar.replaceChildren(caption,body);
  markDates();
  positionCalendar();
}

function commitDates(first,last) {
  const {change} = popup;
  const dates = [first,last].sort();
  closeCalendar();
  change(...dates);
}

async function download(format,chart) {
  if (!applied || busy || transferring) return;
  transferring = true;
  syncExport();
  notice("正在生成 "+format.toUpperCase()+"…");
  const id = revision;
  try {
    const response = await api("/api/export",post({...applied,format,chart}),true);
    const url = URL.createObjectURL(await response.blob());
    const anchor = element("a");
    anchor.href = url;
    const filename = response.headers.get("Content-Disposition")?.split("''")[1];
    anchor.download = filename ? decodeURIComponent(filename) : "消费分析."+format;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    if (id===revision) notice(format.toUpperCase()+" 已生成。");
  } catch (error) {
    if (id===revision) notice(error.message,true);
  } finally {
    transferring = false;
    syncExport();
  }
}

$$("[data-page]").forEach(node=>node.addEventListener("click",() => {
  if (node.dataset.page!==page) {
    page = node.dataset.page;
    if (account) {
      grain = rootGrain();
      showPage();
    }
    else {
      $$("[data-page]").forEach(tab=>tab.removeAttribute("aria-current"));
      node.setAttribute("aria-current","page");
    }
  }
}));
$("#import").addEventListener("click",()=>$("#file").click());
$("#import-empty").addEventListener("click",()=>$("#file").click());
$("#pdf").addEventListener("click",()=>download("pdf"));
$$("[data-png]").forEach(node => node.addEventListener("click",()=>download("png",Number(node.dataset.png))));
$("#clear-day").addEventListener("click",() => {
  fixed = fixedDetail = null;
  syncHeatSelection();
  renderFixedDetail();
  $(".heat-cell[tabindex='0']")?.focus();
});
$("#grain").addEventListener("change",event=>{ grain=event.target.value; schedule(0,true); });
$("#trend-kind").addEventListener("change",event=>{ trendKind=event.target.value; schedule(0,true); });
$("#heat-grain").addEventListener("change",event=>{
  heatGrain=event.target.value;
  fixed=fixedDetail=null;
  $("#heat-detail-title").textContent = {"日":"当日明细","月":"当月明细","年":"当年明细"}[heatGrain];
  renderFixedDetail();
  schedule(0);
});
$("#mode").addEventListener("change",event=>{ difference=event.target.checked; schedule(); });
$("#file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = "";
  $("#import").disabled = true;
  $("#import-empty").disabled = true;
  $("#import").textContent = "正在导入…";
  notice("正在读入账单…");
  try {
    setAccount(await api("/api/import",{body:file,headers:{"X-File-Name":encodeURIComponent(file.name)}}));
  } catch (error) {
    notice(error.message,true);
  } finally {
    $("#import").disabled = false;
    $("#import-empty").disabled = false;
    $("#import").textContent = "导入账单";
  }
});
document.addEventListener("pointerdown",event => {
  if (popup && !calendar.contains(event.target) && !popup.anchor.contains(event.target)) closeCalendar(false);
});
document.addEventListener("keydown",event => {
  if (popup && event.key==="Escape") {
    event.preventDefault();
    closeCalendar();
  }
});
calendar.addEventListener("keydown",event => {
  const current = event.target.dataset.date;
  const shift = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7}[event.key];
  if (!current || !shift) return;
  event.preventDefault();
  const day = new Date(current+"T12:00:00");
  day.setDate(day.getDate()+shift);
  const value = iso(day.getFullYear(),day.getMonth(),day.getDate());
  if (day.getFullYear()!==popup.year || day.getMonth()!==popup.month) {
    calendarMove(day.getFullYear(),day.getMonth());
  }
  $("[data-date='"+value+"']",calendar)?.focus({preventScroll:true});
});
window.addEventListener("resize",()=>{ positionCalendar(); if (account) schedule(200); });
window.addEventListener("scroll",positionCalendar,{passive:true});

(async function start() {
  try {
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem("ledger-view")); } catch {}
    let initial;
    if (saved?.id) {
      try { initial = await api("/api/account/"+encodeURIComponent(saved.id)); }
      catch { saved = null; }
    }
    if (initial) setAccount(initial,saved);
  } catch (error) {
    notice(error.message,true);
  }
})();
