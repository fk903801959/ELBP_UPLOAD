"""生成 Word 版《ELBP 图片上传助手 · 用户操作指导手册》。

运行：
    python tools/make_manual.py
输出：
    docs/ELBP图片上传助手-用户操作手册.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "ELBP图片上传助手-用户操作手册.docx"
SHOT = DOCS / "ui-overview.png"

BLUE = RGBColor(0x16, 0x68, 0xDC)
DARK = RGBColor(0x0F, 0x17, 0x2A)
GRAY = RGBColor(0x6B, 0x72, 0x80)
HEAD_FILL = "1668DC"
SOFT_BLUE = "EAF2FF"
SOFT_AMBER = "FFF7E6"
SOFT_GRAY = "F5F7FA"


# --------------------------------------------------------------------------- #
# 基础排版工具
# --------------------------------------------------------------------------- #
def set_run_font(run, name: str = "宋体", size: float | None = None, bold: bool | None = None,
                 color: RGBColor | None = None) -> None:
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def style_font(style, name: str, size: float, bold: bool = False, color: RGBColor | None = None) -> None:
    style.font.name = name
    style.font.size = Pt(size)
    style.font.bold = bold
    if color is not None:
        style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


PENDING_BREAK = {"value": False}


def heading(doc: Document, text: str, level: int):
    h = doc.add_heading(text, level=level)
    h.paragraph_format.keep_with_next = True
    if PENDING_BREAK["value"]:
        h.paragraph_format.page_break_before = True
        PENDING_BREAK["value"] = False
    return h


def para(doc: Document, text: str = "", *, size: float = 10.5, bold: bool = False,
         color: RGBColor | None = None, align=None, space_after: float = 6,
         indent: bool = False, italic: bool = False):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.45
    if indent:
        p.paragraph_format.first_line_indent = Cm(0.74)
    if text:
        run = p.add_run(text)
        set_run_font(run, size=size, bold=bold, color=color)
        run.font.italic = italic
    return p


def bullet(doc: Document, text: str, symbol: str = "•", size: float = 10.5):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.75)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.4
    run = p.add_run(f"{symbol} {text}")
    set_run_font(run, size=size)
    return p


def shade(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def table(doc: Document, headers: list[str], rows: list[list[str]],
          widths: list[float] | None = None, size: float = 9) -> None:
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    hdr = t.rows[0]
    # 表头跨页重复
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
            p.paragraph_format.line_spacing = 1.25
            run = p.add_run(str(text))
            set_run_font(run, size=size)
    if widths:
        for row in t.rows:
            for i, width in enumerate(widths):
                if i < len(row.cells):
                    row.cells[i].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def callout(doc: Document, title: str, text: str, kind: str = "tip") -> None:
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
        p2.paragraph_format.line_spacing = 1.35
        r2 = p2.add_run(line)
        set_run_font(r2, size=9.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_field(paragraph, instr: str) -> None:
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    fld.append(run)
    paragraph._p.append(fld)


def page_break(doc: Document) -> None:
    # 用“下一段分页前”实现，避免多出一个空白页
    PENDING_BREAK["value"] = True


def remove_empty_before_break(doc: Document) -> None:
    """删掉分页标题前的空段落，避免出现整页空白。"""
    paras = doc.paragraphs
    for i in range(len(paras) - 1):
        try:
            if not paras[i].text.strip() and paras[i + 1].paragraph_format.page_break_before:
                element = paras[i]._element
                element.getparent().remove(element)
        except Exception:
            continue


# --------------------------------------------------------------------------- #
def build() -> Path:
    doc = Document()

    # 页面与默认字体
    section = doc.sections[0]
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(1.9)
    section.header_distance = Cm(1.2)
    section.footer_distance = Cm(1.0)

    normal = doc.styles["Normal"]
    style_font(normal, "宋体", 10.5)
    normal.paragraph_format.line_spacing = 1.45

    style_font(doc.styles["Heading 1"], "微软雅黑", 16, True, RGBColor(0x0F, 0x3F, 0x8C))
    doc.styles["Heading 1"].paragraph_format.space_before = Pt(18)
    doc.styles["Heading 1"].paragraph_format.space_after = Pt(8)
    style_font(doc.styles["Heading 2"], "微软雅黑", 13, True, BLUE)
    doc.styles["Heading 2"].paragraph_format.space_before = Pt(12)
    doc.styles["Heading 2"].paragraph_format.space_after = Pt(5)
    style_font(doc.styles["Heading 3"], "微软雅黑", 11.5, True, DARK)
    doc.styles["Heading 3"].paragraph_format.space_before = Pt(9)
    doc.styles["Heading 3"].paragraph_format.space_after = Pt(4)

    # 页眉页脚
    header_p = section.header.paragraphs[0]
    header_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hr = header_p.add_run("出口锂电包装 · 云端图片批量上传工具")
    set_run_font(hr, name="微软雅黑", size=8.5, color=GRAY)

    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = footer_p.add_run("第 ")
    set_run_font(r1, size=8.5, color=GRAY)
    add_field(footer_p, "PAGE")
    r2 = footer_p.add_run(" 页 / 共 ")
    set_run_font(r2, size=8.5, color=GRAY)
    add_field(footer_p, "NUMPAGES")
    r3 = footer_p.add_run(" 页")
    set_run_font(r3, size=8.5, color=GRAY)

    # ======================= 封面 ======================= #
    for _ in range(2):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("出口锂电包装")
    set_run_font(run, name="微软雅黑", size=30, bold=True, color=RGBColor(0x0F, 0x3F, 0x8C))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("云端图片批量上传工具")
    set_run_font(run, name="微软雅黑", size=26, bold=True, color=RGBColor(0x16, 0x68, 0xDC))

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("用 户 操 作 指 导 手 册")
    set_run_font(run, name="微软雅黑", size=17, color=DARK)

    doc.add_paragraph()

    info = doc.add_table(rows=4, cols=2)
    info.style = "Table Grid"
    info.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta = [
        ("文档版本", "V1.2"),
        ("适用程序", "ELBP图片上传助手.exe（单文件版）"),
        ("适用对象", "关务 / 单证 / 仓库操作员，以及 IT 运维人员"),
        ("更新日期", "2026-11-11"),
    ]
    for i, (key, value) in enumerate(meta):
        c1, c2 = info.rows[i].cells
        shade(c1, SOFT_GRAY)
        c1.width = Cm(3.6)
        c2.width = Cm(9.4)
        k = c1.paragraphs[0].add_run(key)
        set_run_font(k, name="微软雅黑", size=10, bold=True)
        v = c2.paragraphs[0].add_run(value)
        set_run_font(v, name="微软雅黑", size=10)

    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("内部资料 · 请勿外传")
    set_run_font(run, size=9, color=GRAY)

    page_break(doc)

    # ======================= 修订记录与目录 ======================= #
    heading(doc, "修订记录", 1)
    table(
        doc,
        ["版本", "日期", "修订内容", "编制"],
        [
            ["V1.0", "2026-11-10", "首版：网页自动化（信息补录 + 随附单据 + 质检台网页检索）", "IT"],
            ["V1.1", "2026-11-11", "合格性校验改走接口；图片改为目录直取并按序列号去重；打包单文件 exe", "IT"],
            ["V1.2", "2026-11-11", "统一使用系统默认浏览器；不再打开质检台网页；补充本手册", "IT"],
            ["V1.3", "2026-11-13", "图片目录改为内网 10.3.5.83；按实际张数决定类别（5 张 A1~B1，7 张 A1~B3）；"
             "新增“指定生产批次号”；读卡失败自动重试；停止立即生效；信息补录菜单按页面元素直达", "IT"],
            ["V1.3.1", "2026-11-16", "跳过已传满箱号提速（附件清单每批次只读一次，不再重复下载图片）；"
             "修正停在“图片材料提交”页时误把基础信息当列表的问题，并自动切回信息补录标签", "IT"],
            ["V1.3.2", "2026-11-16", "新增附件去重：提交前校验同一箱号同一类别只保留一行，"
             "每批次开始整表清理历史重复；定位并修正 1365 号箱多传 1 张的问题", "IT"],
            ["V1.3.3", "2026-11-16", "修正部分电脑“接管已打开浏览器”失败（CDP 指令 Browser.setDownloadBehavior "
             "不存在）：先校验端口上的浏览器版本，过旧/不兼容时自动改用独立窗口；日志记录浏览器版本", "IT"],
            ["V1.4", "2026-11-17", "新增「后台运行」：最小化浏览器窗口、不抢鼠标即可自动上传；"
             "系统“选择文件”框改为窗口消息填写（不移动鼠标、不需要焦点）；启动参数禁用 Chrome 后台节流；"
             "需要人工时自动还原窗口", "IT"],
            ["V1.4.1", "2026-11-17", "「选择文件」框出现后自动挪到屏幕外，界面上基本看不到；"
             "后台模式轮询加快到 0.06 秒，单张图片加附件约 0.5 秒", "IT"],
            ["V1.5", "2026-11-17", "「不打扰」：你在用电脑时程序等你停手再动；框出现即挪屏外并把焦点还给你；"
             "路径改用窗口消息快速填写（框只存在 0.1~0.2 秒）", "IT"],
            ["V1.5.1", "2026-11-17", "修正纯数字箱号（如 229023648523）被当成“没有读到箱号”："
             "箱号判断改为按单元格识别，不再要求必须含字母", "IT"],
            ["V1.5.2", "2026-11-18", "「选择文件」框恢复为正常显示（不再挪到屏幕外），"
             "避免个别机器上控件加载不到目录、选不到图片卡住；保留后台运行与窗口消息填写", "IT"],
            ["V1.5.3", "2026-11-18", "整轮任务结束（含手动停止）后自动清除浏览器缓存，"
             "不动 Cookie、不影响登录；可用 browser.clear_cache_on_finish 关闭", "IT"],
            ["V1.5.4", "2026-11-18", "修正后台运行时偶发“没有等到系统文件选择框”：浏览器最小化后"
             "文件框会跟着隐藏，现在能直接操作隐藏的框；清缓存改用页面级 CDP（之前的写法在部分版本不支持）", "IT"],
            ["V1.5.5", "2026-11-19", "修正 Edge 电脑上“找到了文件框但点‘打开’不关闭”：优先用窗口消息点按钮"
             "（不受窗口遮挡/DPI/焦点影响），写路径后回读校验；最小化时文件框不出现的电脑第一次就改为前台运行，"
             "不再每张图重复等 20 多秒", "IT"],
            ["V1.5.6", "2026-11-19", "修正新版 Windows 文件框“文件名栏一直是空的”：改为按标准控件 ID 1148 "
             "定位文件名框（不再误选搜索框）；回读为空时不误判，点不开时第二次自动改用键盘粘贴路径", "IT"],
            ["V1.5.7", "2026-11-19", "文件框属于管理员权限进程时（UIPI 拦截），自动弹一次 UAC 启动小助手代为填写/点打开；"
             "主程序保持普通权限，避免管理员模式下浏览器接管/登录异常", "IT"],
            ["V1.5.8", "2026-11-24", "箱照下载地址调整为 http://10.3.5.83:9090/customs-check/<箱号>/"
             "（端口 8080 → 9090，去掉 /images 前缀），文件命名与目录结构不变", "IT"],
            ["V1.5.9", "2026-11-26", "恢复 8080 为主地址，9090 作为备选：主地址查不到图片/连不上时自动改用 9090，"
             "并在日志提示；环境检查也按“主→备”依次探测", "IT"],
            ["V1.5.10", "2026-12-01", "修正旧 config.json（9090 写成主地址）导致一直查不到图片：启动时自动纠正为"
             "“8080 主 / 9090 备”；找不到图片时日志会分别写出主/备地址的探测结果", "IT"],
            ["V1.5.11", "2026-12-04", "提交时遇到“远程服务器 404/5xx/超时”自动重试（5 秒后重试 1 次）；"
             "提交前记录待传类别与文件名，失败时保存页面快照，便于区分客户端/服务器问题", "IT"],
            ["V1.5.12", "2026-12-07", "支持 ED 开头的海关箱号：先查 MES2.5 得到真实条码，"
             "把 > 换成 gt 后再取图；数据库密码用 AES-GCM 加密保存，新增 --mes-test 自检命令", "IT"],
            ["V1.5.13", "2026-12-07", "修复 V1.5.12 启动报 UnboundLocalError（--mes-test 分支局部导入"
             "遮蔽模块级 load_config）；普通启动、自检、MES 测试三条入口回归通过", "IT"],
            ["V1.5.14", "2026-12-07", "修复部分页面“读不到箱号”：可见表格没有时再扫隐藏表格；"
             "8 秒未渲染则临时激活页面再等 12 秒；失败日志列出每张表的表头/行数/箱号行数", "IT"],
        ],
        widths=[1.8, 2.6, 9.6, 1.8],
    )

    heading(doc, "目录", 1)
    toc = [
        "1  工具概述",
        "2  运行环境与前置准备",
        "3  启动与界面说明",
        "4  日常操作（标准作业流程）",
        "5  业务规则说明",
        "6  日志与追溯",
        "7  常见问题（Q&A）",
        "8  配置说明（config.json）",
        "9  运维、升级与备份",
        "10  附录：接口与字段说明",
    ]
    for item in toc:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.left_indent = Cm(0.6)
        run = p.add_run(item)
        set_run_font(run, size=10.5)

    page_break(doc)

    # ======================= 1 工具概述 ======================= #
    heading(doc, "1  工具概述", 1)
    heading(doc, "1.1  这个工具做什么", 2)
    para(
        doc,
        "本工具用于把「单一窗口 → 货物申报 → 商品检验 → 出口锂电包装 → 信息补录」中"
        "状态为“暂存”的批次，逐条自动完成图片材料补录：",
    )
    bullet(doc, "自动查询暂存批次（时间范围：三个月）；")
    bullet(doc, "逐条勾选 → 提交材料 → 读取箱号信息（序号 / 箱号）；")
    bullet(doc, "调云端校验接口判定该箱号是否合格（全部 pass 才允许上传）；")
    bullet(doc, "按箱号从图片服务器取最新照片，并按 A1→A2→A3→A4→B1 依次上传到「随附单据」；")
    bullet(doc, "全过程记录日志，失败原因可追溯。")

    heading(doc, "1.2  能做什么、不做什么", 2)
    table(
        doc,
        ["可以做", "不做（边界）"],
        [
            ["自动勾选批次、提交材料、填写序号、选择类别、上传图片", "不生成、不发送任何海关报文（报文请用 C 端申报工具）"],
            ["调接口校验合格性、按目录取图、去重、自动压缩超限图片", "不修改/删除海关系统里的任何数据"],
            ["记录每一步日志与上传明细 CSV", "不读取、不保存电子口岸卡口令或网站密码"],
        ],
        widths=[8.3, 8.3],
    )

    heading(doc, "1.3  名词解释", 2)
    table(
        doc,
        ["名词", "说明"],
        [
            ["通知编号", "海关下发的补录通知编号，列表第一列，26 位数字"],
            ["生产批次号", "生产批次，形如 L2026…"],
            ["序号", "「箱号信息」里的箱序号（如 105、106），上传时要填到“箱号序号”"],
            ["箱号（SN）", "包装箱的唯一编码，形如 ASKXVE1G43500342，也是云端查图的主键"],
            ["随附单据", "图片材料提交页里的弹窗，用于按箱号上传照片"],
            ["A1-A4 / B1", "包装外观各面图片的类别代码，依次对应 标签面 / SN面 / 封口顶部 / 开口顶部 / UN面"],
            ["总判 / status", "云端质检结论；接口返回的 status 全部为 pass 才算合格"],
        ],
        widths=[3.6, 13.0],
    )

    heading(doc, "1.4  处理流程", 2)
    table(
        doc,
        ["步骤", "动作", "说明"],
        [
            ["1", "查询暂存批次", "自动设置“信息补录状态=暂存”“时间=三个月”，点查询"],
            ["2", "提交材料", "勾选单条记录 → 提交材料 → 进入图片材料提交页"],
            ["3", "读箱号", "从“箱号信息”表读取 序号 + 箱号"],
            ["4", "校验 + 取图", "调校验接口；OK 才按目录地址取每类最新一张图"],
            ["5", "上传", "随附单据弹窗：填序号 → 选类别 → 添加文件 → 上传"],
            ["6", "循环", "回到列表处理下一条，直到全部完成"],
        ],
        widths=[1.5, 4.2, 10.9],
    )

    page_break(doc)

    # ======================= 2 环境 ======================= #
    heading(doc, "2  运行环境与前置准备", 1)
    heading(doc, "2.1  硬件与系统", 2)
    table(
        doc,
        ["项目", "要求"],
        [
            ["操作系统", "Windows 10 / 11（64 位）"],
            ["浏览器", "系统默认的 Chrome 或 Edge（推荐 Edge，版本 ≥ 120）"],
            ["磁盘", "≥ 2 GB 可用空间（图片缓存 + 浏览器配置 + 日志）"],
            ["网络", "能访问单一窗口和 sci.desaybattery.com（内网/VPN）"],
            ["其他", "电子口岸卡 + 读卡器（用于单一窗口登录）"],
        ],
        widths=[3.6, 13.0],
    )

    heading(doc, "2.2  软件准备", 2)
    bullet(doc, "程序本体：ELBP图片上传助手.exe（单文件，无需安装 Python）。")
    bullet(doc, "建议放在本机固定目录，例如 D:\\ELBP图片上传\\，不要放在网络共享盘或 U 盘运行。")

    heading(doc, "2.3  首次部署步骤", 2)
    table(
        doc,
        ["步骤", "操作", "结果"],
        [
            ["1", "新建目录并拷入 exe", "例如 D:\\ELBP图片上传\\ELBP图片上传助手.exe"],
            ["2", "双击 exe", "自动生成配置与目录，并启动浏览器"],
            ["3", "在浏览器中登录单一窗口", "插卡、输入口令，进入办事大厅"],
            ["4", "打开工具界面（同窗口标签页）", "显示“空闲”状态"],
            ["5", "点“开始执行”", "程序先自检环境，通过后自动开始"],
        ],
        widths=[1.5, 6.0, 9.1],
    )
    callout(
        doc,
        "为什么用独立的浏览器窗口？",
        "Chrome/Edge 不允许对“日常使用的配置”开启调试端口；本工具用独立配置目录\n"
        "（browser-profiles\\edge 或 \\chrome）启动专用窗口，登录状态长期保留，与日常浏览器互不影响。\n"
        "注意：不要删除 browser-profiles 目录，否则需要重新登录一次单一窗口。",
    )

    page_break(doc)

    # ======================= 3 界面 ======================= #
    heading(doc, "3  启动与界面说明", 1)
    heading(doc, "3.1  启动后会发生什么", 2)
    bullet(doc, "程序在后台启动本地服务（默认 http://127.0.0.1:8765/，端口被占用时自动换一个）。")
    bullet(doc, "如果调试浏览器没开，自动用系统默认浏览器（Chrome/Edge）拉起一个专用窗口。")
    bullet(doc, "同一窗口自动打开两个标签页：单一窗口 + 本工具操作界面。")
    bullet(doc, "不会再打开云端质检台网页——校验和取图都走接口。")

    if SHOT.exists():
        doc.add_picture(str(SHOT), width=Cm(16.3))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap = doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cr = cap.add_run("图 1  操作界面总览")
        set_run_font(cr, size=8.5, color=GRAY)

    heading(doc, "3.2  界面区域", 2)
    table(
        doc,
        ["区域", "内容"],
        [
            ["顶部状态", "运行编号、当前状态（空闲 / 运行中 / 等待人工 / 出错）"],
            ["操作", "开始执行、停止、打开日志目录"],
            ["当前状态", "当前阶段、正在处理的批次/箱号/类别，以及“需要您操作”的黄色提示"],
            ["统计", "批次、箱号、已上传、跳过、失败 五个计数"],
            ["运行日志", "实时日志（可按级别筛选）、历史运行查看与下载"],
        ],
        widths=[3.2, 13.4],
    )

    heading(doc, "3.3  按钮说明", 2)
    table(
        doc,
        ["按钮", "作用", "什么时候用"],
        [
            ["开始执行", "先自动自检环境，通过后按当前配置批量处理", "日常开工"],
            ["停止", "立即中断：0.5~2 秒内停下（含正在等待的文件对话框、读卡等待）；已点过“上传”的那一箱可能已部分提交，重跑会自动跳过", "需要中断时"],
            ["打开日志目录", "打开 logs 文件夹", "查看/归档日志"],
        ],
        widths=[3.2, 9.0, 4.4],
    )

    heading(doc, "3.4  查询设置", 2)
    table(
        doc,
        ["设置", "说明"],
        [
            ["指定生产批次号", "填了只处理该批次；留空 = 处理查询到的全部暂存批次"],
            ["后台运行", "勾选（默认）后浏览器窗口自动最小化，程序在后台继续执行，可以正常用电脑办公；"
             "取消勾选则按老方式，需要时把窗口拉到前台"],
            ["自定义通知时间", "勾选后选择开始/结束日期（YYYY-MM-DD），点“保存”生效；不勾选按“三个月”"],
        ],
        widths=[4.2, 12.4],
    )
    callout(
        doc,
        "“需要您操作”提示条",
        "当程序需要人工介入（例如登录失效、菜单没找到）时，界面会出现黄色提示条。\n"
        "按提示在浏览器里操作完成后，点击提示条右侧的“继续执行”，任务会从原处接着跑。",
    )

    page_break(doc)

    # ======================= 4 日常操作 ======================= #
    heading(doc, "4  日常操作（标准作业流程）", 1)
    heading(doc, "4.1  开工前检查", 2)
    bullet(doc, "电子口岸卡已插好，读卡器指示灯正常。")
    bullet(doc, "网络/VPN 正常，能打开单一窗口。")
    bullet(doc, "双击 exe，等待浏览器和界面自动打开。")

    heading(doc, "4.2  第一步：点“开始执行”", 2)
    para(doc, "点“开始执行”后，程序会先自动做一次环境自检，全部通过才开始处理：")
    callout(
        doc,
        "只想处理某一个批次？",
        "在「指定生产批次号」里填上批次号（如 L2026…），点“开始执行”就只查这一条（时间范围仍为近三个月）。\n"
        "如果查不到该批次的暂存记录，运行页面会直接提示“未查询到生产批次号 … 的暂存记录”，不会继续执行。",
    )
    table(
        doc,
        ["检查项", "通过标准"],
        [
            ["调试浏览器", "已连接；未启动时会自动拉起"],
            ["海关单一窗口", "HTTP 200"],
            ["云端图片目录", "HTTP 200"],
            ["云端校验接口", "HTTP 200，Key 有效"],
        ],
        widths=[4.2, 12.4],
    )
    para(doc, "任何一项不通过，界面会直接显示原因（例如“云端校验接口无法访问…”），处理好后重新点“开始执行”即可。")
    para(doc, "可选：在「查询设置」里设置通知时间。默认按“三个月”查询；勾选“自定义通知时间”后填开始/结束日期"
              "（YYYY-MM-DD），点“保存”，下一次执行生效。")

    callout(
        doc,
        "后台运行（默认开启）",
        "「操作」区的「后台运行（最小化浏览器，不抢鼠标）」默认勾选：开始后浏览器窗口自动最小化，"
        "程序在后台继续操作。\n"
        "你在用鼠标键盘时它不会弹框（等你停手约 1 秒）。「选择文件」框正常显示，"
        "程序用窗口消息填路径并点「打开」，不移动鼠标；"
        "浏览器最小化后这个框可能跟着隐藏，程序同样能直接操作，不会卡住。\n"
        "只有需要输卡密码、登录失效或读卡失败等人工介入时，以及任务结束时，才会把窗口还原。"
        "极少数电脑最小化时文件框不出现，程序会自动还原窗口并改为前台运行（只还原一次）。\n"
        "整轮任务结束（或手动停止）后程序会自动清除浏览器缓存，不会动 Cookie，登录状态保留。\n"
        "想彻底零打扰：把自动化浏览器窗口拖到第二个虚拟桌面（Win+Ctrl+D 新建），"
        "Windows 不允许别的桌面上的窗口抢当前桌面的焦点，在桌面 1 正常办公即可。",
    )

    heading(doc, "4.3  第二步：登录单一窗口", 2)
    bullet(doc, "在专用浏览器窗口里打开单一窗口，插卡登录。")
    bullet(doc, "登录成功后停留在办事大厅即可，不需要手动点到“信息补录”页面（程序会自己进）。")
    bullet(doc, "若登录后弹出“卡口令强度较低 / 修改密码”提示，程序会自动点「已了解，继续访问应用系统」。")
    bullet(doc, "云端质检台不需要登录，也不需要打开。")

    heading(doc, "4.4  第三步：观察执行", 2)
    bullet(doc, "进度行：当前批次、箱号、类别、文件名；")
    bullet(doc, "统计：已上传 / 跳过 / 失败数量实时变化；")
    bullet(doc, "日志：每一步都有记录，失败行标红。")
    para(doc, "一个单据图片较多时，“加入附件”阶段会比较久（每张约 5~6 秒）；"
              "每个箱号的图片加完后程序会自动提交一次（按箱分批），日志会写“已提交 N 个附件”。")

    heading(doc, "4.5  第四步：人工介入", 2)
    para(doc, "出现黄色提示条时，按提示操作后点“继续执行”。常见情况：")
    table(
        doc,
        ["提示内容", "处理方式"],
        [
            ["检测到未登录 / 登录态失效", "在浏览器里完成卡登录，再点继续"],
            ["没有自动进入信息补录列表页", "手动点到该页面，再点继续"],
            ["上传时需要输入卡密码", "在“请输入密码”窗口输入密码并点“确认”，再点继续"],
            ["无法自动设置查询条件（状态 / 时间）", "程序不再等待：会照常查询，并在结果里只保留“暂存”记录"],
        ],
        widths=[7.6, 9.0],
    )

    heading(doc, "4.6  第五步：结束与核对", 2)
    bullet(doc, "全部完成后状态变为“已完成”，并显示汇总（批次/箱号/上传/跳过/失败）。")
    bullet(doc, "点“打开日志目录”，查看本次运行的 CSV 明细，核对关键箱号。")
    bullet(doc, "抽查建议：失败数 > 0 时，先在日志里按“只看失败”筛查原因。")

    page_break(doc)

    # ======================= 5 业务规则 ======================= #
    heading(doc, "5  业务规则说明", 1)

    heading(doc, "5.1  查询条件", 2)
    bullet(doc, "信息补录状态：暂存")
    bullet(doc, "通知时间：三个月（程序在查询面板上选择“三个月”）")
    bullet(doc, "查询结果按界面顺序逐条处理")
    bullet(doc, "若“信息补录状态”下拉没能自动选中，程序不会停下：会照常查询，并在结果里只保留“暂存”记录")

    heading(doc, "5.2  合格性校验（接口）", 2)
    para(doc, "每个箱号上传前都会调用云端校验接口：")
    table(
        doc,
        ["项目", "内容"],
        [
            ["接口地址", "https://sci.desaybattery.com/api/external/judgment?sn=<箱号>"],
            ["请求方式", "GET"],
            ["请求头", "X-Api-Key: <config.json 的 sci.api_key>"],
            ["判定规则", "返回的 status 里所有键值均为 pass → OK；任一不是 pass 或查无记录 → NG"],
            ["NG 处理", "不下载、不上传，日志记录具体不通过的项（如 piCheck=fail）"],
        ],
        widths=[3.0, 13.6],
    )
    para(doc, "接口异常时：401/403 直接提示 Key 失效并中止；网络中断重试一次，仍失败则中止并提示检查内网。")

    heading(doc, "5.3  图片获取与去重", 2)
    para(doc, "按“箱号”读取图片目录，主地址优先，取不到再自动换备选地址：")
    table(
        doc,
        ["项目", "内容"],
        [
            ["主目录地址", "http://10.3.5.83:8080/images/customs-check/<箱号>/"],
            ["备选目录地址", "http://10.3.5.83:9090/customs-check/<箱号>/ "
             "（主地址 404/连不上/目录里没有图片时自动改用，并在日志提示）"],
            ["文件命名", "<箱号>_<位置>_<序列号>.jpg，例如 UB26B2509642_label_1794328110977.jpg"],
            ["ED 箱号", "ED 开头（如 ED26B001523）先查 MES2.5 得到真实条码 "
             "[)>06SED26B0015231P82041006，把 > 换成 gt 后取图"],
            ["去重规则", "同一“箱号+位置”有多张时，只取序列号最大的一张（即最新一次拍照）"],
            ["下载方式", "按目录实际张数并发下载（默认 4 线程），5 张或 7 张都支持"],
        ],
        widths=[3.0, 13.6],
    )
    para(doc, "ED 开头的箱号不能直接取图：程序先查 MES2.5 的 MES.T_CUSTOMS_CHECK_BOX_PIC 表，"
              "用 like '%ED26B001523%' 找到真实条码，再把条码里的“>”替换成“gt”，"
              "得到类似 [)gt06SED26B0015231P82041006 的取图箱号；类别映射、加附件、上传流程不变。"
              "数据库连接信息在 config.json 的 mes 段，密码用 AES-GCM 加密保存（password_enc），"
              "不在配置里出现明文。可用 “ELBP图片上传助手.exe --mes-test ED26B001523” 验证映射。")

    heading(doc, "5.4  类别映射", 2)
    table(
        doc,
        ["随附单据类别", "含义", "文件名关键字"],
        [
            ["A1", "包装外观各面图片（带标签标记）A1", "label / 标签"],
            ["A2", "包装外观各面图片（带标签标记）A2", "sn / 序列号"],
            ["A3", "包装外观各面图片（带标签标记）A3", "topclose / 封口"],
            ["A4", "包装外观各面图片（带标签标记）A4", "topopen / 开口"],
            ["B1", "包装外观各面图片（带标签标记）B1", "un"],
            ["B2", "包装外观各面图片（带标签标记）B2", "b2"],
            ["B3", "包装外观各面图片（带标签标记）B3", "b3"],
        ],
        widths=[3.4, 10.0, 3.2],
    )
    para(doc, "上传顺序按 config.json 的类别顺序（A1→A2→A3→A4→B1→B2→B3…）。"
              "上传几类由云端目录里去重后的图片张数决定：5 张传 A1~B1，7 张传 A1~B3。")

    heading(doc, "5.5  跳过规则", 2)
    bullet(doc, "某个箱号序号在“随附单据”里**本次需要的全部类别**（5 张时 A1~B1，7 张时 A1~B3）都已存在 → 整箱跳过。")
    bullet(doc, "只传了一部分 → 只补缺失的类别，已存在的不重复上传。")
    bullet(doc, "重复运行是安全的：已传满的箱号不会重复上传。")
    bullet(doc, "跳过很快：附件清单**每批次只读一次**（几百行也只要零点几秒），"
                "已传满的箱号不再下载图片、不再操作页面，通常不到 1 秒/箱。")

    heading(doc, "5.6  图片大小与压缩", 2)
    bullet(doc, "超过 3.5 MB 自动压缩；压缩目标 ≤ 3.9 MB（海关限制 4 MB）。")
    bullet(doc, "压缩参数：长边 2600 px、JPEG 质量 88，必要时逐级降质。")
    bullet(doc, "压缩结果会写进日志（原大小 → 压缩后大小）。")

    heading(doc, "5.7  防错机制", 2)
    bullet(doc, "每箱提交前先自检附件行：同一「箱号序号 + 类别」只允许一行，"
                "发现重复会自动删除；行数与应有类别数不一致时本箱不提交并记失败。")
    bullet(doc, "每个批次开始时会对整张附件表去重一次，历史遗留的重复图片会被自动清理。")
    heading(doc, "5.8  随附单据的提交方式", 2)
    para(doc, "每张图片的处理分两步，和手工操作完全一致：")
    table(
        doc,
        ["步骤", "说明"],
        [
            ["1. 选文件", "选好「箱号序号」和「类别」后，电子口岸客户端会弹出系统文件框，"
                          "程序自动填入本机图片路径并确认，图片随即出现在弹窗列表里"],
            ["2. 点上传", "**每个箱号的图片加完后立即提交一次**（按箱分批），再处理下一个箱号"],
        ],
        widths=[3.4, 13.2],
    )
    callout(
        doc,
        "为什么按箱号分批提交",
        "一次性提交几千张图片会把海关系统压垮，服务端容易超时或报错。\n"
        "按箱提交每次只有 5~7 张，稳定得多；某个箱号失败也只影响它自己，其他箱号照常完成。",
    )
    callout(
        doc,
        "缺图不会提交",
        "如果某个类别（如 A3）没能成功加入，本箱不会提交，并把已加入的图片撤销，"
        "日志会写“缺少 A3，本箱不提交”。下次重跑会自动补齐这一箱。" ,
        kind="warn",
    )
    callout(
        doc,
        "上传时可能需要输入卡密码",
        "点「上传」后如果弹出“请输入密码”，请在弹出的窗口里输入电子口岸卡密码并点“确认”，"
        "然后回到工具界面点“继续执行”。同一会话内只需输入一次。",
    )
    callout(
        doc,
        "读卡失败会自动重试",
        "提交时如果出现「[智能卡核心模块]读取卡内数据失败…」这类提示（多为卡片松动、读卡器抖动或 U 盾掉线），"
        "程序会先自动重试；仍失败会暂停，请你确认卡片插好后点“继续执行”再试一次。",
        kind="warn",
    )
    callout(
        doc,
        "不会重复选同一张图",
        "程序对每个「箱号序号 + 类别」只放一张图；已存在于列表里的类别会跳过，"
        "所以重复运行也不会把同一张图传两遍。",
        kind="warn",
    )

    table(
        doc,
        ["机制", "作用"],
        [
            ["文件名防串箱", "下载到的文件名必须包含当前箱号，否则整箱跳过"],
            ["类别回读", "选完类别后回读输入框文字，不一致则中止该文件"],
            ["上传后校验", "60 秒内未在列表中看到该文件，判定失败并记日志"],
            ["重复跳过", "已存在的类别不重复上传"],
        ],
        widths=[4.0, 12.6],
    )

    page_break(doc)

    # ======================= 6 日志 ======================= #
    heading(doc, "6  日志与追溯", 1)
    heading(doc, "6.1  日志文件", 2)
    para(doc, "每次运行在 logs 目录生成三个同名文件（运行号形如 run-20261111-153000）：")
    table(
        doc,
        ["文件", "用途"],
        [
            ["run-….jsonl", "结构化明细，界面“历史运行”读取它"],
            ["run-….log", "纯文本，便于直接打开阅读"],
            ["run-….csv", "上传明细表：通知编号/批次号/序号/箱号/类别/文件名/结果/说明"],
        ],
        widths=[4.0, 12.6],
    )

    heading(doc, "6.2  在界面里查看", 2)
    bullet(doc, "实时日志：默认显示，可按“只看失败 / 只看警告 / 只看成功”筛选。")
    bullet(doc, "历史运行：右上角下拉选择某次运行 → 自动显示；“下载日志”可导出 .log。")
    bullet(doc, "清屏只清除界面显示，不影响已写入的文件。")

    heading(doc, "6.3  页面快照（排查用）", 2)
    para(
        doc,
        "程序在出错时会自动把当前网页结构存到 logs\\snapshots\\（含 summary.txt、frame-*.html，"
        "记录每层 iframe 的输入框、按钮、表格表头）。页面改版导致找不到按钮时，把该目录发给维护人即可快速定位。",
    )

    heading(doc, "6.4  日志级别", 2)
    table(
        doc,
        ["级别", "含义"],
        [
            ["步骤", "进入新的阶段（查询、勾选、提交材料、校验…）"],
            ["成功", "该动作已完成（含跳过、上传成功）"],
            ["警告", "不影响继续，但需要留意（如图片被压缩、部分类别缺失）"],
            ["失败", "该箱号/文件未完成，需要人工核查"],
        ],
        widths=[3.0, 13.6],
    )

    page_break(doc)

    # ======================= 7 FAQ ======================= #
    heading(doc, "7  常见问题（Q&A）", 1)
    faq = [
        ("Q1  双击 exe 没反应或提示被拦截",
         "单文件 exe 首次启动需要解压，稍等几秒。若仍无窗口，把 exe 加入杀毒/EDR 白名单，"
         "并确认是从本机磁盘运行（不要放网络共享盘）。可在命令行执行 "
         "\"ELBP图片上传助手.exe\" --selftest 查看具体原因。"),
        ("Q1-1  文件框弹出来了，但“文件名”一直空着、点「打开」没反应",
         "V1.5.6 起按 Windows 标准控件 ID 1148 定位文件名框（不再误选右上角的搜索框），"
         "第一次点不开时还会自动改用键盘粘贴路径（Ctrl+A → Ctrl+V）。"
         "若日志出现 elevated=1 … self_elevated=0，说明文件框属于管理员权限的进程"
         "（如电子口岸客户端）；V1.5.7 起会自动弹一次 UAC 启动小助手代为操作，点「是」即可。"
         "不建议把整个程序以管理员身份运行，可能导致浏览器接管/登录异常。"),
        ("Q2  提示“无法连接到调试模式浏览器”",
         "点“开始执行”时程序会自动拉起浏览器；V1.3.3 起会先检查 9222 端口上浏览器的版本，"
         "太旧（或不是 Chrome/Edge）会直接改用独立浏览器窗口；接管失败也会自动切换，"
         "并在日志里写明原因。若仍失败，请把 Chrome/Edge 升级到较新版本，"
         "或关闭占用 9222 端口的程序。"),
        ("Q3  界面和单一窗口分别在两个浏览器里",
         "V1.2 起统一使用系统默认浏览器，并把操作界面开在同一个窗口。若仍是两个浏览器，"
         "说明本机同时装了 Chrome/Edge 且默认浏览器设置不同：关闭旧窗口，重新启动程序即可。"),
        ("Q4  为什么会自动多开一个浏览器窗口",
         "自动化必须使用独立配置目录（browser-profiles），无法接管日常浏览器窗口。"
         "这个专用窗口可以和你的日常浏览同时存在。"),
        ("Q5  开始执行时提示“云端校验接口 401/403”",
         "config.json 里的 sci.api_key 无效或已被轮换。找维护人拿新 Key 填入后，重新点“开始执行”。"),
        ("Q6  校验通过但图片没上传",
         "看日志失败原因：多为“缺少 A2 类别图片”（文件名关键字不匹配）或图片目录里没有该箱号。"
         "把日志中的箱号发给维护人核对云端文件命名。"),
        ("Q6-1  提示“没有读到箱号，本批次未处理”",
         "V1.3 起读箱号会先等表格渲染（最多 25 秒），并兼容“表头与数据分成两张表、"
         "表头写的是 箱号LOTID”的页面结构。若仍失败，程序会自动保存 "
         "logs/snapshots/no-box-rows-* 快照，请把该目录发给维护人。"),
        ("Q7  提示“没有自动进入信息补录列表页”",
         "V1.3 起会先按页面元素 a[menuid=elbp001pre05] / title=信息补录 / data-href 直接点开，"
         "失败再逐级展开父菜单，最后直接打开该菜单的 data-href 新标签页，通常不需要人工。"
         "若仍失败，手动点到 货物申报→商品检验→出口锂电包装→信息补录，再点“继续执行”。"),
        ("Q7-0  当前显示“图片材料提交”页，程序却在这个页面查询",
         "V1.3.1 已修正：程序会识别“真正的信息补录列表”（必须带表头、含通知编号/生产批次号），"
         "不会再被材料页的“基础信息”表骗到；若当前停在材料提交标签页，会先自动切回"
         "「信息补录」标签页再查询。"),
        ("Q7-1  点了“停止”为什么还要等？",
         "V1.3 起停止是立即生效的：所有等待（包括系统文件对话框、读卡加签等待、网络重试）"
         "都会在 0.5~2 秒内中断，界面显示“已停止”。若停在“正在上传”的那一刻，"
         "该箱可能已部分提交，重跑会自动跳过已传好的类别。"),
        ("Q8  上传报“单个文件不能超过 4M”",
         "把 config.json 的 images.compress_when_mb 调小（如 2.5）后重跑该批次；已上传的类别会自动跳过。"),
        ("Q9  中途断电/断网/睡眠",
         "已成功的上传不会重复；重跑时已传满的箱号自动跳过。失败项会在日志里标红。"),
        ("Q10  换电脑或换操作员",
         "把 exe（和 config.json）拷到新电脑，首次运行需重新登录一次单一窗口。"),
        ("Q11  浏览器窗口被误关",
         "点“启动调试浏览器”重新拉起；已登录状态保留，通常无需重新输口令。"),
        ("Q12  能否同时开两个程序实例",
         "不建议。两个实例会争用同一个浏览器端口和同一批批次记录，容易重复上传。"),
    ]
    for q, a in faq:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(q)
        set_run_font(run, name="微软雅黑", size=10.5, bold=True, color=RGBColor(0x0F, 0x3F, 0x8C))
        p2 = doc.add_paragraph()
        p2.paragraph_format.left_indent = Cm(0.4)
        p2.paragraph_format.space_after = Pt(4)
        p2.paragraph_format.line_spacing = 1.4
        r2 = p2.add_run(a)
        set_run_font(r2, size=10)

    page_break(doc)

    # ======================= 8 配置 ======================= #
    heading(doc, "8  配置说明（config.json）", 1)
    para(doc, "配置文件与 exe 同目录，用记事本即可编辑；修改后重启程序（或重新点“开始执行”）生效。")
    table(
        doc,
        ["配置项", "说明", "默认值"],
        [
            ["app.port", "界面端口，被占用时自动 +1", "8765"],
            ["browser.cdp_url", "调试浏览器地址", "http://127.0.0.1:9222"],
            ["browser.auto_launch", "启动时自动拉起调试浏览器", "true"],
            ["browser.prefer_default_browser", "优先使用系统默认浏览器", "true"],
            ["browser.background_mode", "后台运行（最小化浏览器、不抢鼠标）；界面勾选框会写回这里", "true"],
            ["browser.quiet_ms", "后台模式“等你停手”的阈值（毫秒），越大越礼貌、越慢", "900"],
            ["browser.clear_cache_on_finish", "任务结束后清除浏览器缓存（不动 Cookie）", "true"],
            ["customs.url", "单一窗口首页地址", "…deskIndex?menu_id=dec001"],
            ["customs.menu_path", "进入信息补录的菜单文字", "货物申报/商品检验/出口锂电包装/信息补录"],
            ["customs.entry_url", "菜单点不开时直接打开的“信息补录”页面地址", "…/reUploadQuery?ngBasePath=…"],
            ["customs.status_value", "查询条件：信息补录状态", "暂存"],
            ["customs.status_code", "“暂存”在页面里的状态代码（页面隐藏域）", "1"],
            ["customs.time_mode", "通知时间模式：preset=预设，custom=自定义", "preset"],
            ["customs.time_range", "预设模式使用的时间范围", "三个月"],
            ["customs.date_start", "自定义模式：开始日期 YYYY-MM-DD", "—"],
            ["customs.date_end", "自定义模式：结束日期 YYYY-MM-DD", "—"],
            ["customs.time_range", "查询条件：时间范围", "三个月"],
            ["customs.max_records", "每次最多处理批次，0=全部", "0"],
            ["sci.judgment_api", "合格性校验接口", "…/api/external/judgment"],
            ["sci.api_key", "校验接口的 X-Api-Key", "（由维护人提供）"],
            ["sci.image_base_url", "图片目录主地址", "http://10.3.5.83:8080/images/customs-check/"],
            ["sci.image_base_url_fallback", "图片目录备选地址（主地址取不到时改用）",
             "http://10.3.5.83:9090/customs-check/"],
            ["mes.host / mes.port / mes.service_name", "MES2.5 数据库地址", "10.3.4.4 / 1521 / MESDG"],
            ["mes.user", "MES 数据库账号", "mes"],
            ["mes.password_enc", "MES 密码（AES-GCM 加密）", "enc:v1:…"],
            ["mes.connect_timeout_s / mes.query_timeout_s", "连库/查询超时（秒）", "8 / 10"],
            ["sci.request_timeout_s", "单次请求超时（秒）", "20"],
            ["sci.download_workers", "图片并发下载线程数", "4"],
            ["images.compress_when_mb", "超过多少 MB 开始压缩", "3.5"],
            ["images.max_file_mb", "单文件上限", "3.9"],
            ["images.categories", "类别与文件名关键字", "A1~B1"],
        ],
        widths=[5.3, 6.6, 4.7],
        size=8.5,
    )

    # ======================= 9 运维 ======================= #
    heading(doc, "9  运维、升级与备份", 1)
    heading(doc, "9.1  升级程序", 2)
    bullet(doc, "关闭程序 → 用新 exe 覆盖旧文件（config.json 会保留）。")
    bullet(doc, "不要把旧的 browser-profiles 删掉，否则需要重新登录。")
    bullet(doc, "升级后先跑一次“检测环境 + 演练模式”。")

    heading(doc, "9.2  更换 API Key", 2)
    bullet(doc, "用记事本打开 config.json，修改 sci.api_key。")
    bullet(doc, "保存后重新点“开始执行”，自检会提示 Key 是否有效。")

    heading(doc, "9.3  备份与清理", 2)
    table(
        doc,
        ["目录", "是否可删", "说明"],
        [
            ["logs", "可归档", "建议按季度归档 CSV，便于追溯"],
            ["downloads", "可删", "已上传图片的本地缓存，删除不影响系统数据"],
            ["browser-profiles", "不要删", "浏览器配置与登录状态"],
            ["config.json", "不要删", "程序配置"],
        ],
        widths=[4.4, 3.0, 9.2],
    )

    heading(doc, "9.4  重新打包（IT）", 2)
    para(doc, "在源码目录执行 build_exe.bat，脚本会自动安装 PyInstaller、生成图标、打包并自检，")
    para(doc, "输出 dist\\ELBP图片上传助手.exe（约 60 MB）。")

    # ======================= 10 附录 ======================= #
    heading(doc, "10  附录：接口与字段说明", 1)
    heading(doc, "10.1  校验接口示例", 2)
    code_sample = (
        "GET https://sci.desaybattery.com/api/external/judgment?sn=UB2692515319\n"
        "X-Api-Key: sci-ext-****\n"
        "Accept: */*\n\n"
        "{\n"
        '  "ok": true,\n'
        '  "sn": "UB2692515319",\n'
        '  "found": true,\n'
        '  "status": {"overall":"pass","snCheck":"pass","piCheck":"pass","clarity":"pass"}\n'
        "}"
    )
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, "1E1E1E")
    for i, line in enumerate(code_sample.split("\n")):
        p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(line or " ")
        run.font.name = "Consolas"
        run.font.size = Pt(8.5)
        run.font.color.rgb = RGBColor(0xE6, 0xE6, 0xE6)
    doc.add_paragraph()

    heading(doc, "10.2  图片目录示例", 2)
    para(doc, "主地址：GET http://10.3.5.83:8080/images/customs-check/UB26B2509642/")
    para(doc, "备选地址（主地址取不到图片时自动改用）："
              "GET http://10.3.5.83:9090/customs-check/UB26B2509642/")
    code_sample2 = (
        "UB26B2509642_label_1794266995509.jpg\n"
        "UB26B2509642_label_1794328006640.jpg\n"
        "UB26B2509642_label_1794328110977.jpg   ← 同一位置取序列号最大（这张）\n"
        "UB26B2509642_sn_1794328108539.jpg\n"
        "UB26B2509642_topclose_1794328109030.jpg\n"
        "UB26B2509642_topopen_1794328109699.jpg\n"
        "UB26B2509642_un_1794328110348.jpg"
    )
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, SOFT_GRAY)
    for i, line in enumerate(code_sample2.split("\n")):
        p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(line)
        run.font.name = "Consolas"
        run.font.size = Pt(8.5)
    doc.add_paragraph()

    heading(doc, "10.3  使用红线（务必遵守）", 2)
    callout(
        doc,
        "禁止事项",
        "1. 不要删除 browser-profiles 目录（会丢失登录态）。\n"
        "2. 不要同时运行两个程序实例（可能重复上传）。\n"
        "3. 不要在程序运行时手动操作同一个批次（会与自动化冲突）。\n"
        "4. 不要把 exe 放在网络共享盘或 U 盘运行（下载与浏览器配置会异常）。\n"
        "5. 不要把 config.json（含 API Key）发给无关人员。",
        kind="warn",
    )

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(18)
    run = p.add_run("—— 手册结束 ——")
    set_run_font(run, size=9, color=GRAY)

    DOCS.mkdir(parents=True, exist_ok=True)
    remove_empty_before_break(doc)
    doc.save(str(OUT))
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"已生成：{path}")
    print(f"大小：{path.stat().st_size / 1024:.1f} KB")
