# 消费分析助手

在本机浏览器里分析 CSV 或 Excel 账单。可查看支出趋势、类别支出与消费构成，也可分别选择两组日期和类别，对比支出差额、趋势和消费日历。

## 运行

需要 Python 3.12。Windows PowerShell 中进入源码目录后运行：

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py --open
~~~

默认地址为 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)。端口被占用时可传入 `--port 8767`。依赖安装后，程序可离线运行。服务仅监听本机，导入的账单在本机处理。Windows 上的导出图优先使用微软雅黑。

## 试用

1. 点击「导入账单」，选择 `data/两年模拟账单.csv` 或 `data/十年模拟消费账单_2017-2026.xlsx`。导入后默认展示完整账单日期范围。
2. 在「统计」筛选日期与类别。趋势可按年、月、周、日汇总，也可点击横轴区间下钻。
3. 在「对比」分别调整 A、B 两组日期与类别。悬停趋势图查看金额，点击消费日历格子查看固定明细。
4. 使用「导出 PDF」或图表旁的「PNG」导出当前分析。「账单与模板」可下载导入模板。

导入需要日期、类别、金额三列，最多十年，只统计有效的正数流出。类别包括餐饮、交通、生活、教育、娱乐、购物、转账、理财、其他。未知类别归入其他。账单内无支出的日期按零元统计，覆盖范围外的日期不计入日均。

所有随仓库附带的账单均由 `generate_data.py` 合成。使用运行项目的 Python 执行 `generate_data.py` 可重新生成 CSV 和模板。传入 `--ten-year` 和输出路径可生成十年 Excel。

## 代码结构

- `ledger.py` 使用 pandas 读取、清洗和汇总账单。
- `charts.py`、`web_charts.py` 使用 Matplotlib 绘图，并生成浏览器交互所需的坐标。
- `app.py` 提供本机 HTTP 服务，`exporting.py` 生成 PDF。
- `static/` 包含浏览器界面、日期选择和图表交互。第三方组件的许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。
