"""生成《ELBP 图片上传助手 · 技术原理说明》，输出到桌面。

运行：
    python tools/make_tech_doc.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = Path.home() / "Desktop"
if not DESKTOP.exists():
    DESKTOP = Path.home() / "OneDrive" / "Desktop"
OUT = DESKTOP / "ELBP图片上传助手-技术原理说明.docx"

BLUE = RGBColor(0x16, 0x68, 0xDC)
DARK = RGBColor(0x0F, 0x17, 0x2A)
GRAY = RGBColor(0x6B, 0x72, 0x80)
HEAD_FILL = "1668DC"
SOFT_BLUE = "EAF2FF"
SOFT_AMBER = "FFF7E6"
SOFT_GRAY = "F5F7FA"


def set_run_font(run, name="宋体", size=None, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def para(doc, text="", *, size=10.5, bold=False, color=None, space_after=6,
         indent=False, mono=False, align=None):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.4
    if indent:
        p.paragraph_format.first_line_indent = Cm(0.74)
    if text:
        run = p.add_run(text)
        set_run_font(run, name="Consolas" if mono else "宋体", size=size, bold=bold, color=color)
    return p


def bullet(doc, text, size=10.5):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.75)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.4
    run = p.add_run("• " + text)
    set_run_font(run, size=size)
    return p


def shade(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def table(doc, headers, rows, widths=None, size=8.8):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    hdr = t.rows[0]
    tr_pr = hdr._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))
    for i, text in enumerate(headers):
        cell = hdr.cells[i]
        shade(cell, HEAD_FILL)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(text)
        set_run_font(run, name="微软雅黑", size=size, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for row in rows:
        cells = t.add_row().cells
        for i, text in enumerate(row):
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.2
            run = p.add_run(str(text))
            set_run_font(run, size=size)
    if widths:
        for row in t.rows:
            for i, width in enumerate(widths):
                if i < len(row.cells):
                    row.cells[i].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def callout(doc, title, text, kind="tip"):
    fill = SOFT_BLUE if kind == "tip" else SOFT_AMBER if kind == "warn" else SOFT_GRAY
    color = RGBColor(0x0F, 0x3F, 0x8C) if kind == "tip" else RGBColor(0x92, 0x40, 0x0E)
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, fill)
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(title)
    set_run_font(run, name="微软雅黑", size=9.5, bold=True, color=color)
    for line in text.split("\n"):
        p2 = cell.add_paragraph()
        p2.paragraph_format.space_after = Pt(2)
        p2.paragraph_format.line_spacing = 1.3
        r2 = p2.add_run(line)
        set_run_font(r2, size=9.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def code_block(doc, text):
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, SOFT_GRAY)
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.15
    run = p.add_run(text)
    set_run_font(run, name="Consolas", size=8.2)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def build():
    doc = Document()
    section = doc.sections[0]
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)

    for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3", "Title"):
        try:
            st = doc.styles[style_name]
            st.font.name = "微软雅黑"
            st.font.color.rgb = DARK
            rpr = st.element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = OxmlElement("w:rFonts")
                rpr.append(rfonts)
            rfonts.set(qn("w:eastAsia"), "微软雅黑")
            rfonts.set(qn("w:ascii"), "微软雅黑")
            rfonts.set(qn("w:hAnsi"), "微软雅黑")
        except Exception:
            pass
    doc.styles["Normal"].font.size = Pt(10.5)
    for name, size in (("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11.5)):
        doc.styles[name].font.size = Pt(size)
        doc.styles[name].font.bold = True
        doc.styles[name].font.color.rgb = BLUE

    # 封面
    para(doc, "", space_after=40)
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("ELBP 图片上传助手")
    set_run_font(run, name="微软雅黑", size=26, bold=True, color=DARK)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = sub.add_run("技术原理说明")
    set_run_font(run, name="微软雅黑", size=18, bold=True, color=BLUE)
    para(doc, "", space_after=10)
    line = doc.add_paragraph()
    line.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = line.add_run("单一窗口『信息补录 → 随附单据』箱照批量上传的自动化实现")
    set_run_font(run, size=10.5, color=GRAY)
    para(doc, "", space_after=70)

    table(
        doc,
        ["项目", "内容"],
        [
            ["文档版本", "对应程序 V1.5.10"],
            ["编写日期", "2026-12-03"],
            ["适用读者", "维护人员 / IT / 需要了解实现细节的使用者"],
            ["运行环境", "Windows 10/11（x64），Chrome 或 Edge 110+，内网/VPN"],
            ["交付形态", "单文件 exe + 本地网页控制台 + config.json"],
        ],
        widths=[4.0, 12.6],
        size=9.5,
    )

    para(doc, "", space_after=30)
    callout(
        doc,
        "阅读提示",
        "本文说明“为什么这样做”，不涉及具体业务数据。文中出现的地址、端口、阈值均来自默认配置，\n"
        "现场如做过调整，以 config.json 为准。",
    )

    # 目录（手工列出）
    doc.add_page_break()
    h = doc.add_heading("目录", level=1)
    h.paragraph_format.space_before = Pt(0)
    for item in (
        "1  工具定位与交付形态",
        "2  总体架构与线程模型",
        "3  浏览器接管与后台运行",
        "4  单一窗口页面自动化",
        "5  系统文件对话框自动化（核心难点）",
        "6  管理员权限与 UIPI：小助手进程",
        "7  云端校验、取图与图片处理",
        "8  可靠性、幂等与可观测性",
        "9  配置、打包与升级",
        "10  已知限制与设计取舍",
        "附录 A  关键代码文件索引",
        "附录 B  关键常量与默认值",
    ):
        para(doc, item, size=10.5, space_after=4)

    # 1
    doc.add_page_break()
    doc.add_heading("1  工具定位与交付形态", level=1)
    para(doc, "本工具解决的是单一窗口“信息补录 → 随附单据”里最费手工的一步：把云端质检台拍的箱照，"
              "按箱号、按类别逐张加入附件并提交上传。它不替代业务系统，只做“人肉点击”的自动化。", indent=True)
    para(doc, "三个关键约束决定了整体设计：", space_after=3)
    bullet(doc, "只能操作已登录的浏览器：不保存卡密码，遇到需要输密码/读卡时暂停等人工处理；")
    bullet(doc, "一次只提交一箱：每箱图片加完立即点一次“上传”，不能把几千张图堆在一个请求里；")
    bullet(doc, "不能打断办公：后台运行时浏览器最小化，文件选择框不抢鼠标、不抢焦点。")
    para(doc, "")
    para(doc, "交付物是一个 PyInstaller 打包的单文件 exe（内置 Python、Playwright、pywinauto 等依赖），"
              "双击后在 127.0.0.1 启动一个本地 Flask 控制台，用系统默认浏览器打开。"
              "所有状态、日志、下载的图片都落在 exe 同目录下：", indent=True)
    code_block(
        doc,
        "ELBP图片上传助手.exe\n"
        "config.json              # 运行参数\n"
        "logs\\                    # 运行日志（jsonl/log/csv）与失败快照\n"
        "downloads\\               # 按批次/箱号存放下载的图片\n"
        "browser-profiles\\        # 独立浏览器窗口的专用配置目录",
    )

    # 2
    doc.add_heading("2  总体架构与线程模型", level=1)
    para(doc, "按职责分为四层，层与层之间只通过明确的接口交互：", indent=True)
    code_block(
        doc,
        "┌─────────────────────────────────────────────────────────────┐\n"
        "│ 界面层   static/index.html + app.js（900ms 轮询 /api/state） │\n"
        "├─────────────────────────────────────────────────────────────┤\n"
        "│ 控制层   app.py（Flask :8765） + pipeline.Runner（工作线程） │\n"
        "├─────────────────────────────────────────────────────────────┤\n"
        "│ 自动化层 customs.py（页面）  filedialog.py（系统文件框）      │\n"
        "│          dialog_helper.py（管理员权限小助手，独立进程）       │\n"
        "├─────────────────────────────────────────────────────────────┤\n"
        "│ 数据层   sci.py（校验/取图） images.py（映射/压缩）           │\n"
        "│          envcheck.py（预检） config.py（配置合并）            │\n"
        "└─────────────────────────────────────────────────────────────┘",
    )
    para(doc, "线程模型：", space_after=3)
    bullet(doc, "Flask 以 threaded 模式运行，只负责收发状态和指令；")
    bullet(doc, "Runner 在单独的工作线程里跑整轮任务，Playwright 的同步 API 只在这条线程里使用；")
    bullet(doc, "界面每 900ms 拉一次 /api/state?after=N，N 是日志游标，只取增量，避免整页刷新；")
    bullet(doc, "Windows 文件框的查找/填写/点击也在工作线程里完成；UIPI 场景下另有独立的管理员助手进程。")
    para(doc, "")
    para(doc, "状态机是一份带锁的字典：stage（阶段）、message、current（批次/箱号/类别/文件）、"
              "counters（批次、箱号、上传、跳过、失败）以及 need_user/hint。"
              "日志是另一份环形缓冲（默认保留 3000 条），同时落盘为 .jsonl / .log / .csv。", indent=True)

    # 3
    doc.add_heading("3  浏览器接管与后台运行", level=1)
    para(doc, "自动化不新开无痕窗口，而是接管用户已经登录的浏览器：", indent=True)
    bullet(doc, "先请求 http://127.0.0.1:9222/json/version，解析浏览器版本；主版本 < 100 时直接放弃接管"
                "（老版本不支持需要的 CDP 指令）；")
    bullet(doc, "用 Playwright 的 connect_over_cdp 连接，取 contexts[0]，复用现有 Cookie/登录态；")
    bullet(doc, "接管失败或版本过旧时，自动降级为 launch_persistent_context 启动独立窗口"
                "（专用 browser-profiles 目录），只需人工登录一次。")
    para(doc, "")
    para(doc, "后台运行的实现：", space_after=3)
    bullet(doc, "通过 CDP 的 Browser.setWindowBounds 把浏览器窗口最小化；失败时用 win32 ShowWindow 兜底；")
    bullet(doc, "启动参数带 --disable-background-timer-throttling、--disable-backgrounding-occluded-windows、"
                "--disable-renderer-backgrounding、--disable-features=CalculateNativeWinOcclusion，"
                "避免最小化后页面定时器/弹层被节流；")
    bullet(doc, "操作界面开在用户自己的浏览器里，不跟着自动化窗口一起被最小化；")
    bullet(doc, "只有在需要输卡密码、登录失效、读卡失败、任务结束等人工节点，才把窗口还原到前台。")

    # 4
    doc.add_heading("4  单一窗口页面自动化", level=1)
    para(doc, "页面自动化以“可观测的页面元素”为准，不依赖固定坐标，也不依赖固定等待时间；"
              "所有关键步骤都带超时、重试和失败快照。", indent=True)

    doc.add_heading("4.1  进入信息补录", level=2)
    bullet(doc, "优先按菜单项定位：a[menuid=\"elbp001pre05\"] / a[title=\"信息补录\"] / a[data-href*=\"reUploadQuery\"]，"
                "用 JS click，折叠菜单也能点开；")
    bullet(doc, "失败则逐级展开父菜单（货物申报 → 商品检验 → 出口锂电包装）后再点；")
    bullet(doc, "仍失败则直接打开菜单的 data-href（或配置里的 customs.entry_url）到新标签页。")

    doc.add_heading("4.2  查询与列表解析", level=2)
    bullet(doc, "查询条件：状态=暂存、通知时间=三个月或自定义区间、可选“指定生产批次号”；"
                "strict_filter=true 时，条件设不上会暂停等人工确认，避免误传全量数据；")
    bullet(doc, "列表页判定必须同时满足“有表头 + 含通知编号/生产批次号”，并排除材料页的“基础信息”表；"
                "停在材料页时会先切回「信息补录」标签页；")
    bullet(doc, "同时兼容 bootstrap-table（表头/表体分表）与 layui 表格；分页大小不足时会提示；")
    bullet(doc, "读取记录后按通知编号/生产批次号定位行，勾选复选框，再点「提交材料」，等待新标签页出现。")

    doc.add_heading("4.3  箱号表与随附单据", level=2)
    bullet(doc, "箱号表兼容“表头与数据分属两张表”“异步加载”“纯数字 LOTID（如 229023648523）”等情况；"
                "表头按前缀匹配，单元格用正则识别，最多等 25 秒，失败时保存 logs/snapshots/no-box-rows-*；")
    bullet(doc, "随附单据弹窗使用固定选择器：#docBtn、#gNoName/#gNoValue、#attTypeCodeName/#attTypeCode、"
                "#othereciq_doc_select_files、.layui-layer-btn0（上传）/btn1（关闭）；")
    bullet(doc, "类别下拉是 autocompleter：先清空，再输入类别代码，等建议列表出现后点选，最后校验隐藏域的值；")
    bullet(doc, "点「添加文件」后，通过列表行数变化 + 序号/类别匹配判断是否真的加进去了；"
                "同时监听页面 alert 与 layer toast（如“文件过大”“用户未选择文件!”）。")

    doc.add_heading("4.4  按箱提交、去重与跳过", level=2)
    bullet(doc, "每箱图片逐个加入，全部到齐后才点一次「上传」；某类别没加成功则本箱不提交，并撤销已加入的图；")
    bullet(doc, "提交前 verify_seq_attachments 自检：同一“箱号序号 + 类别”只保留一行；")
    bullet(doc, "每个批次开始时 dedupe_all_attachments 对整表去重，避免历史残留导致多传；")
    bullet(doc, "每个批次只读一次附件清单并缓存为 done_map；若某箱号的目标类别都已存在，直接跳过，"
                "不再下载图片、不再操作页面（提速关键）。")

    # 5
    doc.add_heading("5  系统文件对话框自动化（核心难点）", level=1)
    para(doc, "电子口岸客户端的 choosefile 弹出的是 Windows 原生文件框（#32770），"
              "不是浏览器的 file input，Playwright 的 filechooser 事件收不到，必须用 Win32 层的能力处理。", indent=True)

    doc.add_heading("5.1  找到正确的框和输入框", level=2)
    bullet(doc, "按类名 #32770 + 标题（选择文件/打开/保存）识别；隐藏的框还要求 owner 是 Chrome_WidgetWin，"
                "避免误抓杀毒软件等其它程序的对话框；")
    bullet(doc, "可见框优先于隐藏框，避免抓到上一次失败残留的旧框；")
    bullet(doc, "文件名输入框按 Windows 标准控件 ID 1148 定位（ComboBoxEx32 → ComboBox → Edit）。"
                "新版文件框右上角的“搜索框”也是 Edit，早期按宽度猜会填错地方，1148 是稳定锚点。")

    doc.add_heading("5.2  填路径的三种手段", level=2)
    table(
        doc,
        ["方式", "适用场景", "说明"],
        [
            ["WM_SETTEXT + 回读", "标准文件框（首选，前台/后台都先走）",
             "约 1ms，不依赖焦点、不怕窗口被遮挡。老式 MFC 框回读能得到路径；"
             "新版 shell 框回读为空但已生效，检测到 1148 控件时按成功处理。"],
            ["UI Automation", "窗口消息无效、控件自绘", "按“文件名”ComboBox → Edit 设置文本，写完回读校验。"],
            ["键盘粘贴", "前两种都失败（前台模式）",
             "把框拉到前台 → 点文件名框 → Ctrl+A → Ctrl+V；敲键盘前先确认前台确实是该对话框，"
             "避免把路径打进浏览器。"],
        ],
        widths=[3.4, 5.0, 8.2],
    )

    doc.add_heading("5.3  点“打开”", level=2)
    bullet(doc, "首选 BM_CLICK 窗口消息：不移动鼠标、不需要窗口在前台，也不怕被浏览器盖住；")
    bullet(doc, "关不掉时升级为“把框拉到前台（AttachThreadInput + SetForegroundWindow）+ 真实鼠标点击”，"
                "再兜底 WM_COMMAND(IDOK)、回车；")
    bullet(doc, "真实鼠标点击受 DPI 缩放和窗口 z 序影响，曾经在 125%/150% 缩放的电脑上点偏，"
                "所以窗口消息必须是第一选择。")

    doc.add_heading("5.4  最小化后的隐藏框与“不打扰”", level=2)
    bullet(doc, "浏览器最小化时，它拥有的文件框会跟着整个隐藏；程序允许查找隐藏框，"
                "并通过窗口消息填写、点击，不需要为了拿框而还原窗口；")
    bullet(doc, "每次加图前检查用户空闲时长（GetLastInputInfo），低于 browser.quiet_ms（默认 900ms）就等，"
                "避免在用户正在操作时弹框；")
    bullet(doc, "可选的 mute_dialog（默认关闭）会把框瞬移到屏幕外；由于个别机器上会导致控件取不到目录，"
                "默认不启用，优先“正常显示 + 窗口消息”。")

    # 6
    doc.add_heading("6  管理员权限与 UIPI：小助手进程", level=1)
    para(doc, "现场有一类电脑：电子口岸的 WebSocket 服务（CNEPortPub.WebSocketServer.exe）以管理员权限运行，"
              "文件框属于该进程。Windows 的 UIPI 会静默丢弃普通权限程序发给高完整性进程的窗口消息和模拟输入，"
              "表现为“框找到了、路径填不进去、点打开没反应”。", indent=True)
    para(doc, "解决思路不是把整个程序提权（会导致浏览器接管/登录异常），而是只把“操作文件框”这一步交给提权助手：", indent=True)
    code_block(
        doc,
        "主程序（普通权限）                         管理员小助手（同版本 exe）\n"
        "   │  检测文件框进程 elevated=1 / open_failed=5      │\n"
        "   │  ShellExecuteW(\"runas\")  ────────────────►  --dialog-helper --port P --token T\n"
        "   │  监听 127.0.0.1:P（随机端口）  ◄──── 连回并校验 token\n"
        "   │  {\"op\":\"fill\",\"hwnd\":...,\"path\":...}  ──►  填路径 + 点打开\n"
        "   │  ◄──────────────────  {\"ok\":true}             │\n"
        "   │  任务结束 {\"op\":\"quit\"}  ───────────────►  退出",
    )
    bullet(doc, "UAC 只在第一次遇到这种文件框时弹一次，后续图片复用同一个助手；")
    bullet(doc, "助手只监听 127.0.0.1 随机端口，并用 32 位随机 token 校验，任务结束自动退出；")
    bullet(doc, "主程序始终保持普通权限，浏览器接管、单一窗口登录与原来一致；")
    bullet(doc, "UAC 被拒绝或账号无管理员权限时，日志会给出明确提示，不影响其它电脑的正常使用。")

    # 7
    doc.add_heading("7  云端校验、取图与图片处理", level=1)
    doc.add_heading("7.1  合格性校验", level=2)
    bullet(doc, "GET https://sci.desaybattery.com/api/external/judgment?sn=<箱号>，Header 带 X-Api-Key；")
    bullet(doc, "返回 status 里的所有键都为 pass 才算 OK；任一 fail 视为 NG，不上传；")
    bullet(doc, "401/403 直接提示 Key 失效；网络错误重试一次；")

    doc.add_heading("7.2  图片目录与主备地址", level=2)
    bullet(doc, "主地址：http://10.3.5.83:8080/images/customs-check/<箱号>/；")
    bullet(doc, "备选地址：http://10.3.5.83:9090/customs-check/<箱号>/；")
    bullet(doc, "主地址 404、目录里 0 张、连接失败时自动改查备选；转备选成功会在日志提示一次；")
    bullet(doc, "旧配置（V1.5.8 把 9090 写成主地址）在启动时自动纠正为“8080 主 / 9090 备”；")
    bullet(doc, "主地址连续 2 次连接失败后，本次运行后续箱号直接走备选，避免每箱都等超时；")
    bullet(doc, "目录页是纯 HTTP 的文件列表，用正则提取 href；文件名规则 <箱号>_<位置>_<序列号>.jpg，"
                "同一“箱号+位置”只取序列号最大的一张。")

    doc.add_heading("7.3  类别映射与压缩", level=2)
    bullet(doc, "类别数量由实际张数决定：5 张 → A1~B1，6 张 → A1~B2，7 张 → A1~B3；")
    bullet(doc, "先按文件名关键字匹配（label/sn/topclose/topopen/un 等），剩余文件按文件名顺序补位并标记“猜测”；")
    bullet(doc, "下载默认 4 线程并发，失败重试 2 次，先写 .part 再原子改名；")
    bullet(doc, "单文件超过 4MB 会被海关拒绝：超过 3.5MB 先用 Pillow 压缩，目标 3.9MB 以下。")

    # 8
    doc.add_heading("8  可靠性、幂等与可观测性", level=1)
    doc.add_heading("8.1  立即停止", level=2)
    bullet(doc, "全局 CancelToken；StopRequested 继承 BaseException，不会被普通的 except Exception 吞掉；")
    bullet(doc, "所有等待（网络、页面、文件框轮询）都走 util.sleep/poll，每 100ms 检查一次停止信号；"
                "实测点击“停止”后 0.1~0.5 秒内中断。")

    doc.add_heading("8.2  幂等与防重复", level=2)
    bullet(doc, "提交前自检 + 每批整表去重（见 4.4）；")
    bullet(doc, "图片文件按名称落盘，已存在且非空则直接复用；")
    bullet(doc, "下载后校验文件名包含当前箱号，防止串箱；")
    bullet(doc, "已传满的箱号在下载前就跳过。")

    doc.add_heading("8.3  日志与快照", level=2)
    bullet(doc, "每次运行生成 run-*.jsonl（结构化）、run-*.log（人读）、run-*.csv（上传明细）；")
    bullet(doc, "失败时自动保存页面快照（HTML + 控件摘要）到 logs/snapshots/<原因>-<时间>/；")
    bullet(doc, "界面按游标增量拉日志，支持历史运行查看与 CSV 下载；")
    bullet(doc, "任务结束（含手动停止）自动用页面级 CDP 指令 Network.clearBrowserCache 清缓存，"
                "不动 Cookie，登录状态保留。")

    doc.add_heading("8.4  开始前预检", level=2)
    bullet(doc, "检查调试浏览器 9222 是否可用（必要时自动拉起）；")
    bullet(doc, "探测单一窗口地址与图片目录（主/备依次），只要有一个通就继续；")
    bullet(doc, "调用校验接口做一次轻量探测，确认 API Key 与内网连通；")
    bullet(doc, "检查日志/下载/快照目录是否可写。")

    # 9
    doc.add_heading("9  配置、打包与升级", level=1)
    para(doc, "所有可调参数集中在 config.json，程序启动时与内置默认值深度合并，缺项自动补默认：", indent=True)
    table(
        doc,
        ["配置项", "作用", "默认值"],
        [
            ["browser.cdp_url", "调试浏览器地址", "http://127.0.0.1:9222"],
            ["browser.auto_launch", "启动时自动拉起调试浏览器", "true"],
            ["browser.background_mode", "后台运行（最小化、不抢焦点）", "true"],
            ["browser.quiet_ms", "用户空闲多久才动手（毫秒）", "900"],
            ["browser.mute_dialog", "是否把文件框挪到屏幕外（有风险）", "false"],
            ["browser.clear_cache_on_finish", "结束后清浏览器缓存", "true"],
            ["customs.status_value", "查询状态", "暂存"],
            ["customs.time_range", "通知时间范围", "三个月"],
            ["customs.step_timeout_ms", "页面步骤超时（毫秒）", "25000"],
            ["sci.image_base_url", "图片主地址", "…:8080/images/customs-check/"],
            ["sci.image_base_url_fallback", "图片备选地址", "…:9090/customs-check/"],
            ["sci.download_workers", "图片下载并发数", "4"],
            ["images.compress_when_mb", "超过多少 MB 开始压缩", "3.5"],
            ["images.max_file_mb", "单文件上限", "3.9"],
        ],
        widths=[5.4, 7.4, 3.8],
    )
    para(doc, "打包使用 PyInstaller（onefile），把 Python 运行时、Playwright 驱动、pywinauto、Pillow 等一起塞进 exe；"
              "exe 支持 --selftest，用于快速检查配置目录、依赖与权限是否正常。"
              "升级时通常只需替换 exe；如果版本说明里提到新配置项，建议整包替换或按说明补配置。", indent=True)

    # 10
    doc.add_heading("10  已知限制与设计取舍", level=1)
    bullet(doc, "页面结构依赖：单一窗口升级改版后，选择器可能失效；程序会保存失败快照，便于快速修正；")
    bullet(doc, "原生文件框依赖 Windows 控件行为：不同版本/不同安全软件可能有差异，因此同时保留窗口消息、"
                "UIA、键盘三条路径；")
    bullet(doc, "UIPI 场景需要一次 UAC：这是 Windows 的安全边界，无法在普通权限下绕过；")
    bullet(doc, "文件框由客户端控件创建，无法做到“完全不出现”；程序把它的存在时间压到约 1 秒，"
                "并在后台模式下尽量不抢焦点；")
    bullet(doc, "彻底零打扰的物理上限：把自动化浏览器窗口放到另一个虚拟桌面（Windows 不允许跨桌面抢前台）；")
    bullet(doc, "4MB 单文件限制由海关系统决定，只能靠压缩规避；")
    bullet(doc, "内网/VPN 断开、读卡器异常、卡密码错误等仍需人工介入，程序会暂停并提示。")

    # 附录
    doc.add_page_break()
    doc.add_heading("附录 A  关键代码文件索引", level=1)
    table(
        doc,
        ["文件", "职责"],
        [
            ["app.py", "Flask 控制台、/api/start|stop|state、配置读写"],
            ["core/pipeline.py", "Runner：批次循环、箱号循环、下载/上传编排、状态与计数"],
            ["core/customs.py", "单一窗口页面自动化：查询、列表、箱号、随附单据、去重、提交"],
            ["core/filedialog.py", "Windows 文件框：查找、填路径（WM_SETTEXT/UIA/键盘）、点打开、隐藏框"],
            ["core/dialog_helper.py", "UIPI 场景的管理员小助手（本地回环 + token 协议）"],
            ["core/sci.py", "合格性校验、图片目录解析、主备地址、并发下载"],
            ["core/images.py", "类别映射、文件名安全化、超限压缩"],
            ["core/envcheck.py", "开始前环境预检"],
            ["core/cancel.py", "停止令牌与可中断等待"],
            ["core/applog.py", "运行日志（jsonl/log/csv）与历史读取"],
            ["core/config.py", "默认配置、深度合并、路径解析"],
            ["core/browser.py", "CDP 接管、独立窗口、窗口最小化/还原"],
            ["static/index.html / app.js", "本地控制台界面与增量状态轮询"],
        ],
        widths=[6.0, 10.6],
    )

    doc.add_heading("附录 B  关键常量与默认值", level=1)
    table(
        doc,
        ["常量", "值", "说明"],
        [
            ["本地控制台端口", "127.0.0.1:8765", "被占用时自动 +1"],
            ["CDP 端口", "127.0.0.1:9222", "Chrome/Edge 调试端口"],
            ["最低 CDP 主版本", "100", "低于此版本直接改用独立窗口"],
            ["页面默认超时", "25000 ms", "browser.default_timeout_ms"],
            ["箱号表等待", "25000 ms", "超时保存快照"],
            ["加图后等待行", "20000 ms", "按 0.3s 轮询"],
            ["停止检查间隔", "100 ms", "util.sleep/poll"],
            ["文件框轮询", "60 ms（后台）/150 ms（前台）", "quiet 模式"],
            ["图片下载并发", "4", "sci.download_workers"],
            ["压缩阈值", "3.5 MB → 3.9 MB", "images.compress_when_mb/max_file_mb"],
            ["用户空闲阈值", "900 ms", "browser.quiet_ms"],
        ],
        widths=[4.6, 5.2, 6.8],
    )

    para(doc, "")
    para(doc, "—— 完 ——", align=WD_ALIGN_PARAGRAPH.CENTER, color=GRAY)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT))
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"已生成：{path}")
    print(f"大小：{path.stat().st_size / 1024:.1f} KB")
