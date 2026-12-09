"""离线自测：用本地模拟页面验证 DOM 解析与上传动作（不访问真实系统）。

运行：
    python tests/mock_ui_test.py
需要本机安装 Chrome 或 Edge（用 channel 启动无头浏览器）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from core import images, util  # noqa: E402
from core.applog import RunLogger  # noqa: E402
from core.config import ensure_dirs, load_config  # noqa: E402
from core.customs import CATEGORY_ORDER, CustomsPortal  # noqa: E402

LIST_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>信息补录</title></head><body>
<div id="app">
  <div class="toolbar"><button id="submit">提交材料</button></div>
  <table id="list">
    <thead><tr>
      <th></th><th>通知编号</th><th>生产批次号</th><th>出口企业名称</th>
      <th>海关通知时间</th><th>信息补录状态</th>
    </tr></thead>
    <tbody>
      <tr><td><input type="checkbox"></td>
          <td>2026111110500<br>1000686529743</td>
          <td>L2026111110422<br>0000075111020</td>
          <td>惠州市德赛电池有限公司</td><td>2026-11-11 10:50:18</td><td>暂存</td></tr>
      <tr><td><input type="checkbox"></td>
          <td>2026111110000<br>9000786445779</td>
          <td>L2026111110958<br>8000786444379</td>
          <td>惠州市德赛电池有限公司</td><td>2026-11-11 10:00:26</td><td>暂存</td></tr>
    </tbody>
  </table>
</div>
<script>
document.getElementById('submit').addEventListener('click', () => {
  document.body.innerHTML = `
  <div class="tabs"><span>信息补录</span></div>
  <button id="attach">随附单据</button>
  <table id="base"><tbody><tr><td>通知编号</td><td>20261111105001000686529743</td></tr></tbody></table>
  <h3>箱号信息</h3>
  <table id="boxes">
    <thead><tr><th>序号</th><th>箱号</th><th>包装设计代码</th></tr></thead>
    <tbody>
      <tr><td>105</td><td>ASKXVE1G43500342</td><td>PKG001</td></tr>
      <tr><td>106</td><td>ASKXVE1G43500337</td><td>PKG001</td></tr>
    </tbody>
  </table>`;
  document.getElementById('attach').addEventListener('click', showModal);
});
function showModal() {
  if (document.getElementById('layui-layer1')) return;
  const layer = document.createElement('div');
  layer.id = 'layui-layer1';
  layer.className = 'layui-layer layui-layer-page';
  layer.style.cssText = 'position:fixed;left:30px;top:30px;width:820px;background:#fff;border:1px solid #2f6fb3;z-index:99';
  layer.innerHTML = `
    <div class="layui-layer-title" style="background:#1668dc;color:#fff;padding:8px 12px">随附单据</div>
    <div class="layui-layer-content" style="padding:10px">
      <div id="othereciqDocContent">
        <form id="othereciq_doc_form">
          <table class="percent-100"><tbody>
            <tr><td>箱号序号</td><td>
              <input type="hidden" id="gNoValue">
              <input type="text" id="gNoName" class="autocompleter-node">
              <div class="autocompleter"><ul class="autocompleter-list"></ul></div>
            </td></tr>
            <tr><td>随附单据文件类别</td><td>
              <input type="hidden" id="attTypeCode">
              <input type="text" id="attTypeCodeName" class="autocompleter-node">
              <div class="autocompleter"><ul class="autocompleter-list"></ul></div>
            </td></tr>
            <tr><td>选择随附文件</td><td>
              <button type="button" id="othereciq_doc_select_files">添加文件</button>
              <input id="fileInput" type="file" style="display:none">
            </td></tr>
          </tbody></table>
        </form>
        <table id="othereciqDocTable">
          <thead><tr><th>序号</th><th>类别</th><th>箱号序号</th><th>文件名称</th><th>操作</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </div>
    <div class="layui-layer-btn layui-layer-btn-c">
      <a class="layui-layer-btn0">上传</a><a class="layui-layer-btn1">关闭</a>
    </div>`;
  document.body.appendChild(layer);

  const GNO = [{code: 'LOT105', label: '105'}, {code: 'LOT106', label: '106'}];
  const CATS = ['A1', 'A2', 'A3', 'A4', 'B1'].map(c => ({code: c, label: c + '-包装外观各面图片（带标签标记）' + c}));

  function bind(id, options, onPick) {
    const input = document.getElementById(id);
    const list = input.parentElement.querySelector('.autocompleter-list');
    input.addEventListener('click', () => {
      list.innerHTML = options.map(o => `<li data-code="${o.code}">${o.label}</li>`).join('');
    });
    list.addEventListener('click', (e) => {
      if (e.target.tagName !== 'LI') return;
      input.value = e.target.textContent.trim();
      const hidden = input.parentElement.querySelector('input[type=hidden]');
      if (hidden) hidden.value = e.target.getAttribute('data-code');
      list.innerHTML = '';
      if (onPick) onPick();
    });
  }
  function maybeChoose() {
    if (document.getElementById('gNoValue').value && document.getElementById('attTypeCode').value) {
      document.getElementById('othereciq_doc_select_files').click();
    }
  }
  bind('gNoName', GNO, maybeChoose);
  bind('attTypeCodeName', CATS, maybeChoose);

  const fileInput = document.getElementById('fileInput');
  document.getElementById('othereciq_doc_select_files').addEventListener('click', () => {
    fileInput.click();
  });

  // 真实页面：选完文件立刻把记录加进表格（客户端控件回调），最后统一“上传”
  fileInput.addEventListener('change', () => {
    const seq = document.getElementById('gNoName').value;
    const gval = document.getElementById('gNoValue').value;
    const cat = document.getElementById('attTypeCodeName').value;
    const cval = document.getElementById('attTypeCode').value;
    const f = fileInput.files[0];
    if (!seq || !gval || !cat || !cval || !f) { return; }
    const body = document.querySelector('#othereciqDocTable tbody');
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${body.children.length + 1}</td><td>${cat}</td><td>${seq}</td><td>${f.name}</td><td><button type="button" class="del">删除</button></td>`;
    tr.querySelector('.del').addEventListener('click', () => tr.remove());
    body.appendChild(tr);
    fileInput.value = '';
  });

  layer.querySelector('.layui-layer-btn0').addEventListener('click', () => {
    window.__uploaded = true;
    layer.remove();
  });
  layer.querySelector('.layui-layer-btn1').addEventListener('click', () => layer.remove());
}
</script>
</body></html>
"""


FILTER_HTML = """
<!doctype html><html><head><meta charset="utf-8"></head><body>
<table id="form">
 <tr><td>通知编号</td><td><input id="notice"></td><td>生产批次号</td><td><input id="batch"></td></tr>
 <tr><td>信息补录状态</td><td><input id="status" readonly></td><td>通知时间</td><td><input id="d1"> 至 <input id="d2"></td></tr>
</table>
<div id="panel" style="display:none;position:absolute;top:220px;left:140px;background:#fff;border:1px solid #ccc;width:160px">
  <div class="opt">暂存</div><div class="opt">已申报</div>
</div>
<table id="list"><thead><tr><th></th><th>通知编号</th><th>生产批次号</th><th>出口企业名称</th><th>海关通知时间</th><th>信息补录状态</th><th>操作</th></tr></thead>
<tbody>
 <tr><td><input type="checkbox"></td><td>2026111110500<br>1000686529743</td><td>L2026111110422<br>0000075111020</td><td>惠州市德赛电池有限公司</td><td>2026-11-11 10:50:18</td><td>暂存</td><td></td></tr>
 <tr><td><input type="checkbox"></td><td>2026111010500<br>1000686529000</td><td>L2026111010422<br>0000075111000</td><td>惠州市德赛电池有限公司</td><td>2026-11-10 10:50:18</td><td>已申报</td><td></td></tr>
</tbody></table>
<script>
document.getElementById('status').addEventListener('click', () => { document.getElementById('panel').style.display='block'; });
document.getElementById('panel').addEventListener('click', e => {
  if (e.target.classList.contains('opt')) {
    document.getElementById('status').value = e.target.textContent.trim();
    document.getElementById('panel').style.display='none';
  }
});
Array.from(document.querySelectorAll('#list td')).forEach(td => td.addEventListener('click', () => { window.__tableClicked = true; }));
</script>
</body></html>
"""

FILTER_HTML_NO_DROPDOWN = (
    FILTER_HTML.replace(
        "document.getElementById('status').addEventListener('click', () => { document.getElementById('panel').style.display='block'; });",
        "",
    ).replace(
        """document.getElementById('panel').addEventListener('click', e => {
  if (e.target.classList.contains('opt')) {
    document.getElementById('status').value = e.target.textContent.trim();
    document.getElementById('panel').style.display='none';
  }
});""",
        "",
    )
)


BOOTSTRAP_HTML = """
<!doctype html><html><head><meta charset="utf-8"></head><body>
<div class="row">
  <div class="col-sm-4">
    <div class="itswLable"><label class="control-label">信息补录状态</label></div>
    <div class="itswInput">
      <input type="hidden" id="declStatus" name="declStatus" value="">
      <input type="text" id="declStatusName" name="declStatusName" autocomplete="off">
      <div class="autocompleter"><ul class="autocompleter-list"></ul></div>
    </div>
  </div>
  <div class="col-sm-4">
    <div class="itswLable"><label class="control-label">通知时间</label></div>
    <div class="itswInput"><input type="text" id="startTimeStr" name="startTimeStr" value="2026-08-11"></div>
  </div>
</div>
<div align="center">
  <button class="btn btn-sm btn-primary" type="button" onclick="queryBtnClick()">
    <span class="fa fa-search"></span>&nbsp;&nbsp;查询
  </button>
</div>
<div class="bootstrap-table">
  <div class="fixed-table-header">
    <table class="itswTable"><thead><tr><th>通知编号</th><th>生产批次号</th><th>状态</th><th>甲</th><th>乙</th></tr></thead></table>
  </div>
  <div class="fixed-table-body">
    <table class="itswTable"><tbody>
      <tr><td>20261111105001000686529743</td><td>L20261111104220000075111020</td><td>暂存</td><td>x</td><td>y</td></tr>
    </tbody></table>
  </div>
</div>
<script>
function queryBtnClick() { window.__queried = true; }
const ctrl = document.getElementById('declStatusName');
const list = document.querySelector('.autocompleter-list');
ctrl.addEventListener('click', show);
ctrl.addEventListener('focus', show);
function show() { list.innerHTML = '<li data-code="1">1-暂存</li><li data-code="2">2-已申报</li>'; }
list.addEventListener('mousedown', e => {
  if (e.target.tagName === 'LI') {
    ctrl.value = e.target.textContent.trim();
    document.getElementById('declStatus').value = e.target.getAttribute('data-code');
  }
});
</script>
</body></html>
"""


def _tiny_jpeg() -> bytes:
    """生成一张可下载的最小 JPEG。"""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 200, 200)).save(buf, "JPEG")
    return buf.getvalue()


MENU_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>单一窗口</title></head><body>
<ul class="sidebar-menu">
  <li><a class="J_menuItem" title="货物申报" href="#">货物申报</a>
    <ul>
      <li><a title="商品检验" href="#">商 品 检 验</a>
        <ul>
          <li><a title="出口锂电包装" href="#">出口锂电包装</a>
            <ul>
              <li><a menuid="elbp001pre05" title="信息补录" data-index="03"
                     data-href="https://swapp.singlewindow.cn:443/elbpwebserver/sw/elbp/view/reUploadQuery?ngBasePath=https%3A%2F%2Fswapp.singlewindow.cn%3A443%2Felbpwebserver%2F"
                     class="J_menuItem S_menuItem">信 息 补 录</a></li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </li>
</ul>
<script>
  document.querySelector('a[menuid]').addEventListener('click', function () {
    window.__menuClicked = true;
  });
</script>
</body></html>
"""


SPLIT_BOX_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>图片材料提交</title></head><body>
<h3>箱号信息</h3>
<table class="grid-head"><thead><tr>
  <th></th><th>序号</th><th>箱号LOTID</th>
</tr></thead></table>
<table class="grid-body"><tbody>
  <tr><td><input type="checkbox"></td><td>14</td><td>UB26A2518001</td></tr>
  <tr><td><input type="checkbox"></td><td>27</td><td>UB26A2518014</td></tr>
  <tr><td><input type="checkbox"></td><td>37</td><td>UB26A2518024</td></tr>
</tbody></table>
</body></html>
"""

LAZY_BOX_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>图片材料提交</title></head><body>
<h3>箱号信息</h3>
<table class="grid-head"><thead><tr>
  <th></th><th>序号</th><th>箱号LOTID</th>
</tr></thead></table>
<table class="grid-body"><tbody id="body"></tbody></table>
<script>
  setTimeout(function () {
    var rows = [['14', 'UB26A2518001'], ['27', 'UB26A2518014'], ['37', 'UB26A2518024']];
    var body = document.getElementById('body');
    rows.forEach(function (r) {
      var tr = document.createElement('tr');
      tr.innerHTML = '<td><input type="checkbox"></td><td>' + r[0] + '</td><td>' + r[1] + '</td>';
      body.appendChild(tr);
    });
  }, 1200);
</script>
</body></html>
"""


BOX_NUMERIC_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>图片材料提交</title></head><body>
<div>基础信息</div>
<table id="baseInfo"><tbody>
  <tr><th>通知编号</th><td>2026111710500600069160552</td><th>生产批次号</th><td>L20261117104841000080196172</td></tr>
  <tr><th>出口企业</th><td>91441324MAD8BH7B9T</td><th>状态</th><td>暂存</td></tr>
</tbody></table>
<div>箱号信息</div>
<div class="bootstrap-table"><div class="fixed-table-container">
  <div class="fixed-table-header"><table class="itswTable table"><thead><tr>
    <th class="bs-checkbox"><div class="th-inner"><input type="checkbox" disabled></div></th>
    <th data-field="gNo"><div class="th-inner"><span>序号</span></div></th>
    <th data-field="lotid"><div class="th-inner"><span>箱号LOTID</span></div></th>
  </tr></thead></table></div>
  <div class="fixed-table-body">
    <table id="boxTable" class="itswTable table">
      <thead><tr>
        <th class="bs-checkbox"><div class="th-inner"><input type="checkbox" disabled></div></th>
        <th data-field="gNo"><div class="th-inner"><span>序号</span></div></th>
        <th data-field="lotid"><div class="th-inner"><span>箱号LOTID</span></div></th>
      </tr></thead>
      <tbody>
        <tr data-index="0"><td class="bs-checkbox"><input type="checkbox" disabled></td><td>6</td><td>229023648523</td></tr>
        <tr data-index="1"><td class="bs-checkbox"><input type="checkbox" disabled></td><td>15</td><td>229023648851</td></tr>
        <tr data-index="2"><td class="bs-checkbox"><input type="checkbox" disabled></td><td>33</td><td>229023649286</td></tr>
      </tbody>
    </table>
  </div>
</div></div>
</body></html>
"""

BIG_ATTACH_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>随附单据</title></head><body>
<table id="othereciqDocTable">
  <thead><tr><th>序号</th><th>类别</th><th>箱号序号</th><th>文件名称</th><th>操作</th></tr></thead>
  <tbody id="rows"></tbody>
</table>
<script>
  var body = document.getElementById('rows');
  var html = '';
  for (var i = 1; i <= 400; i++) {
    html += '<tr><td>' + i + '</td>' +
            '<td>包装外观各面图片（带标签标记）A1</td>' +
            '<td>' + (i % 125 + 1) + '</td>' +
            '<td>UB26A2518' + String(1000 + i) + '_label.jpg</td><td></td></tr>';
  }
  body.innerHTML = html;
</script>
</body></html>
"""


TABS_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>单一窗口</title></head><body>
<div class="tabs">
  <a class="J_menuTab" title="信息补录" href="#"
     onclick="document.getElementById('listWrap').style.display='block';document.getElementById('matWrap').style.display='none';return false;">信息补录</a>
  <a class="J_menuTab" title="图片材料提交" href="#"
     onclick="document.getElementById('listWrap').style.display='none';document.getElementById('matWrap').style.display='block';return false;">图片材料提交</a>
</div>

<div id="matWrap">
  <h3>基础信息</h3>
  <table><tbody>
    <tr><td>通知编号</td><td>202611121430010006877594</td>
        <td>生产批次号</td><td>L2026111214211200078773443</td><td>状态</td><td>暂存</td></tr>
    <tr><td>出口企业</td><td>914413007436809912</td><td></td><td></td><td></td><td></td></tr>
  </tbody></table>
  <h3>箱号信息</h3>
  <table><thead><tr><th></th><th>序号</th><th>箱号LOTID</th></tr></thead>
    <tbody><tr><td><input type="checkbox"></td><td>13</td><td>ASKE25N8G44202525</td></tr></tbody></table>
</div>

<div id="listWrap" style="display:none">
  <table id="list">
    <thead><tr><th></th><th>通知编号</th><th>生产批次号</th><th>出口企业名称</th>
      <th>海关通知时间</th><th>信息补录状态</th></tr></thead>
    <tbody>
      <tr><td><input type="checkbox"></td><td>202611121430010006877594</td>
          <td>L2026111214211200078773443</td><td>惠州市德赛电池有限公司</td>
          <td>2026-11-12 14:30:01</td><td>暂存</td></tr>
    </tbody>
  </table>
</div>
</body></html>
"""


DUP_ATTACH_HTML = """
<!doctype html><html><head><meta charset="utf-8"><title>随附单据</title></head><body>
<table id="othereciqDocTable">
  <thead><tr><th>序号</th><th>类别</th><th>箱号序号</th><th>文件名称</th><th>操作</th></tr></thead>
  <tbody id="dupbody">
    <tr><td>1</td><td>包装外观各面图片（带标签标记）A1</td><td>105</td>
        <td>ASKXVE1G43500342_label.jpg</td><td><button class="del">删除</button></td></tr>
    <tr><td>2</td><td>包装外观各面图片（带标签标记）A1</td><td>105</td>
        <td>ASKXVE1G43500342_label.jpg</td><td><button class="del">删除</button></td></tr>
    <tr><td>3</td><td>包装外观各面图片（带标签标记）A2</td><td>105</td>
        <td>ASKXVE1G43500342_sn.jpg</td><td><button class="del">删除</button></td></tr>
  </tbody>
</table>
<script>
  document.querySelectorAll('#dupbody .del').forEach(function (btn) {
    btn.addEventListener('click', function () { btn.closest('tr').remove(); });
  });
</script>
</body></html>
"""


class Ctl:
    dry_run = False

    def __init__(self) -> None:
        self.stage_text = ""

    def stage(self, text: str) -> None:
        self.stage_text = text

    def ask_user(self, reason: str) -> None:  # pragma: no cover
        raise AssertionError(f"不该需要人工：{reason}")

    def checkpoint(self) -> None:
        pass

    def snapshot(self, page, prefix: str) -> None:
        pass


def main() -> int:
    cfg = load_config()
    # 离线用例统一走“前台模式”，避免等用户空闲、挪窗口这些依赖真机输入的逻辑
    cfg["browser"]["background_mode"] = False
    dirs = ensure_dirs(cfg)
    log = RunLogger(dirs["log"])
    log.new_run("mock")
    ctl = Ctl()
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        print(("  √ " if cond else "  × ") + name + (f"  [{detail}]" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(accept_downloads=True)
        page = ctx.new_page()
        page.set_content(LIST_HTML)

        portal = CustomsPortal(ctx, cfg, log, ctl)
        portal.page = page

        print("[1] 列表解析")
        records = portal.read_records(page)
        check("解析出 2 条记录", len(records) == 2, str(len(records)))
        if records:
            check("通知编号", records[0].notice == "20261111105001000686529743", records[0].notice)
            check("生产批次号", records[0].batch == "L20261111104220000075111020", records[0].batch)
            check("状态", records[0].status == "暂存", records[0].status)

        print("[2] 勾选记录")
        ok = portal.select_record(records[0])
        check("勾选成功", ok)
        checked = page.locator("#list tbody tr").first.locator("input[type=checkbox]").is_checked()
        check("复选框已选中", checked)

        print("[3] 提交材料 → 图片材料提交页")
        material = portal.submit_material(records[0])
        check("拿到材料页", material is page)
        check("页面出现随附单据按钮", page.locator("#attach").count() == 1)

        print("[4] 箱号信息")
        boxes = portal.read_boxes(page)
        check("解析出 2 个箱号", len(boxes) == 2, str(len(boxes)))
        if boxes:
            check("序号 105", boxes[0].seq == "105", boxes[0].seq)
            check("箱号", boxes[0].box == "ASKXVE1G43500342", boxes[0].box)

        print("[4-1] 箱号信息：纯数字 LOTID（表头/数据分表）")
        # 2026-11-17 现场批次 L20261117104841000080196172 的页面结构
        probe = ctx.new_page()
        try:
            probe.set_content(BOX_NUMERIC_HTML)
            numeric_boxes = portal.read_boxes(probe)
            check("解析出 3 个纯数字箱号", len(numeric_boxes) == 3, str(len(numeric_boxes)))
            if numeric_boxes:
                check("序号 6", numeric_boxes[0].seq == "6", numeric_boxes[0].seq)
                check("箱号 229023648523", numeric_boxes[0].box == "229023648523", numeric_boxes[0].box)
                check("第 3 行箱号", numeric_boxes[2].box == "229023649286", numeric_boxes[2].box)

            # 有些页面把箱号表放在隐藏的页签/容器里：可见扫描应读不到，带 include_hidden 要能读到
            probe.set_content(
                BOX_NUMERIC_HTML.replace(
                    '<div class="bootstrap-table">',
                    '<div class="bootstrap-table" style="display:none">',
                )
            )
            _t_vis, _h_vis, rows_vis = portal._locate_box_table(probe)
            _t_hid, _h_hid, rows_hid = portal._locate_box_table(probe, include_hidden=True)
            check("隐藏的箱号表：可见扫描读不到", rows_vis == 0, str(rows_vis))
            check("隐藏的箱号表：include_hidden 能读到 3 行", rows_hid == 3, str(rows_hid))
        finally:
            probe.close()

        print("[5] 随附单据弹窗")
        modal = portal.open_attachments(page)
        check("弹窗已定位", modal is not None)
        check("初始无附件", len(portal.read_attachments(page)) == 0)

        print("[6] 加入附件（原生文件框由脚本填写）")
        import core.filedialog as filedialog

        original_choose = filedialog.choose_file

        def fake_choose(path, timeout=20.0, background=False, restore_to=0, allow_hidden=None, mute=False):
            page.set_input_files("#fileInput", str(path))
            return True

        filedialog.choose_file = fake_choose
        sample = dirs["download"] / "test_sample.jpg"
        if not sample.exists():
            from PIL import Image

            Image.new("RGB", (400, 300), (200, 210, 220)).save(sample, "JPEG")
        try:
            ok, msg = portal.add_attachment_file("105", "A1", sample, page)
            check("加入 A1 成功", ok, msg)
            rows = portal.read_attachments(page)
            check("附件列表有 1 条", len(rows) == 1, str(len(rows)))
            if rows:
                check("类别识别 A1", rows[0].code == "A1", rows[0].code)
                check("箱号序号 105", rows[0].seq == "105", rows[0].seq)
                check("文件名", rows[0].name == "test_sample.jpg", rows[0].name)

            ok, msg = portal.add_attachment_file("105", "A3", sample, page)
            check("加入 A3 成功", ok, msg)
            rows = portal.read_attachments(page)
            codes = {r.code for r in rows}
            check("已有 A1/A3", codes == {"A1", "A3"}, str(codes))
        finally:
            filedialog.choose_file = original_choose

        print("[7] 跳过已存在的判断（模拟）")
        done = {r.code for r in rows if r.seq == "105"}
        need = [c for c in CATEGORY_ORDER if c not in done]
        check("需要补 A2/A4/B1", need == ["A2", "A4", "B1"], str(need))

        print("[7.1] 统一提交（点一次上传）")
        sub_ok, sub_msg = portal.submit_attachments(page)
        check(
            "提交后弹窗关闭",
            sub_ok and page.evaluate("() => !!window.__uploaded"),
            sub_msg,
        )

        print("[8] 云端校验接口 + 图片列表（本地模拟）")
        import copy
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from urllib.parse import parse_qs, urlparse

        from core.sci import SciClient, SciError

        mock_jpeg = _tiny_jpeg()

        class _MockSci(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                parsed = urlparse(self.path)
                path = parsed.path
                if path == "/api/external/judgment":
                    if self.headers.get("X-Api-Key") != "test-key":
                        return self._send(403, b'{"ok": false, "error": "\xe6\xb2\xa1\xe6\x9d\x83\xe9\x99\x90"}', "application/json")
                    sn = (parse_qs(parsed.query).get("sn") or [""])[0]
                    if sn.startswith("NONE"):
                        payload = {"ok": True, "sn": sn, "found": False}
                    elif sn.startswith("NG"):
                        payload = {
                            "ok": True,
                            "sn": sn,
                            "found": True,
                            "status": {"overall": "fail", "snCheck": "pass", "piCheck": "fail", "clarity": "pass"},
                        }
                    else:
                        payload = {
                            "ok": True,
                            "sn": sn,
                            "found": True,
                            "status": {"overall": "pass", "snCheck": "pass", "piCheck": "pass", "clarity": "pass"},
                        }
                    return self._send(200, json.dumps(payload).encode(), "application/json")
                if path.startswith("/images/customs-check/"):
                    sn = path.strip("/").split("/")[2]
                    if sn.startswith("NONE"):
                        return self._send(404, b"not found", "text/plain")
                    files = [
                        f"{sn}_label_100.jpg",
                        f"{sn}_label_300.jpg",
                        f"{sn}_label_200.jpg",
                        f"{sn}_sn_150.jpg",
                        f"{sn}_topclose_120.jpg",
                        f"{sn}_topopen_130.jpg",
                        f"{sn}_un_140.jpg",
                        f"{sn}_un_90.jpg",
                    ]
                    body = (
                        "<html><body><a href='../'>../</a>"
                        + "".join(f'<a href="{name}">{name}</a>' for name in files)
                        + "</body></html>"
                    )
                    return self._send(200, body.encode(), "text/html; charset=utf-8")
                if path.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")):
                    return self._send(200, mock_jpeg, "image/jpeg")
                return self._send(404, b"no", "text/plain")

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockSci)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        mock_cfg = copy.deepcopy(cfg)
        mock_cfg["sci"].update(
            {
                "judgment_api": base + "/api/external/judgment",
                "api_key": "test-key",
                "image_base_url": base + "/images/customs-check/",
            }
        )
        client = SciClient(mock_cfg, log)

        good = client.judge("SNPASS123")
        check("校验：全 pass 判 OK", good.found and good.ok, good.message)
        bad = client.judge("NG12345")
        check("校验：任一非 pass 判 NG", bad.found and not bad.ok and "piCheck" in bad.message, bad.message)
        missing = client.judge("NONE123")
        check("校验：查不到记录", not missing.found, missing.message)

        strict = SciClient({**mock_cfg, "sci": {**mock_cfg["sci"], "api_key": "bad-key"}}, log)
        try:
            strict.judge("SNPASS123")
            check("校验：错误 Key 报错", False)
        except SciError as exc:
            check("校验：错误 Key 报错", "鉴权失败" in str(exc), str(exc)[:60])

        refs = client.list_images("SNPASS123")
        positions = {r.position: r for r in refs}
        check("图片列表：8 个文件去重成 5 张", len(refs) == 5, str([r.name for r in refs]))
        check("图片列表：label 取序列号最大", positions.get("label") and positions["label"].serial == 300, str(positions.get("label")))
        check("图片列表：un 取序列号最大", positions.get("un") and positions["un"].serial == 140, str(positions.get("un")))

        dl_dir = dirs["download"] / "_mocksci"
        files = client.download("SNPASS123", dl_dir)
        check("下载：5 张", len(files) == 5, str([f.name for f in files]))
        mapping3, guessed3 = images.map_categories(files, cfg["images"]["categories"])
        check("下载：能映射 A1~B1", not guessed3 and [mapping3.get(c) is not None for c in CATEGORY_ORDER] == [True] * 5, str(mapping3.keys()))
        for path in list(dl_dir.glob("*")):
            path.unlink()
        dl_dir.rmdir()

        # 主地址没有 / 连不上时，自动改用备选地址
        alt = SciClient(
            {
                **mock_cfg,
                "sci": {
                    **mock_cfg["sci"],
                    "image_base_url": base + "/no-images/",
                    "image_base_url_fallback": base + "/images/customs-check/",
                },
            },
            log,
        )
        refs_alt = alt.list_images("SNPASS123")
        check("图片列表：主地址 404 时改用备选", len(refs_alt) == 5, str(len(refs_alt)))

        down = SciClient(
            {
                **mock_cfg,
                "sci": {
                    **mock_cfg["sci"],
                    "image_base_url": "http://127.0.0.1:1/x/",
                    "image_base_url_fallback": base + "/images/customs-check/",
                },
            },
            log,
        )
        refs_down = down.list_images("SNPASS123")
        check("图片列表：主地址连不上时改用备选", len(refs_down) == 5, str(len(refs_down)))

        empty = SciClient(
            {
                **mock_cfg,
                "sci": {
                    **mock_cfg["sci"],
                    "image_base_url": base + "/no-images/",
                    "image_base_url_fallback": base + "/also-no/",
                },
            },
            log,
        )
        check("图片列表：主备都没有时返回空", empty.list_images("SNPASS123") == [])

        server.shutdown()

        print("[9] 查询条件：按标签定位“信息补录状态”下拉")
        page2 = ctx.new_page()
        page2.set_content(FILTER_HTML)
        portal.page = page2
        ok = portal._set_status(page2)
        check("自动选中“暂存”", ok)
        check("输入框值已变为暂存", page2.locator("#status").input_value() == "暂存", page2.locator("#status").input_value())
        check("没有误点结果表格里的“暂存”", not page2.evaluate("() => !!window.__tableClicked"))
        recs = portal.read_records(page2, only_status="暂存")
        check("结果只保留暂存记录", len(recs) == 1 and recs[0].status == "暂存", str([r.status for r in recs]))

        print("[10] 查询条件：没有下拉面板时直接写值")
        page3 = ctx.new_page()
        page3.set_content(FILTER_HTML_NO_DROPDOWN)
        portal.page = page3
        ok2 = portal._set_status(page3)
        check("无下拉也能写入状态", ok2 and page3.locator("#status").input_value() == "暂存")

        print("[11] 真实页面结构：bootstrap-table + 带 &nbsp; 的按钮")
        page4 = ctx.new_page()
        page4.set_content(BOOTSTRAP_HTML)
        portal.page = page4
        found = portal.read_records(page4, only_status="暂存")
        check("能从表头/表体分离的表格读到记录", len(found) == 1, str([r.title for r in found]))
        clicked = util.click_button(page4, "查询", timeout_ms=3000)
        check("能点中带图标的“查询”按钮", clicked and page4.evaluate("() => !!window.__queried"))
        status_ok = portal._set_status(page4)
        check("状态下拉（autocompleter 结构）选中暂存", status_ok and page4.locator("#declStatus").input_value() == "1")
        check("显示值含暂存", "暂存" in page4.locator("#declStatusName").input_value(),
              page4.locator("#declStatusName").input_value())

        # 模拟被误选成“已申报”，程序应能纠正回“暂存”
        page4.evaluate(
            "() => { document.getElementById('declStatus').value='2';"
            "document.getElementById('declStatusName').value='2-已申报'; }"
        )
        fixed = portal._set_status(page4)
        check("能从“已申报”纠正为“暂存”",
              fixed and page4.locator("#declStatus").input_value() == "1",
              page4.locator("#declStatus").input_value())

        print("[12] 自定义通知时间（配置页 YYYY-MM-DD）")
        page5 = ctx.new_page()
        page5.set_content('<input id="startTimeStr"><input id="endTimeStr">')
        date_cfg = copy.deepcopy(cfg)
        date_cfg["customs"].update(
            {"time_mode": "custom", "date_start": "2026-01-01", "date_end": "2026-03-31"}
        )
        date_portal = CustomsPortal(ctx, date_cfg, log, ctl)
        date_portal.page = page5
        ok_date = date_portal._set_time_range(page5)
        check(
            "自定义起止日期写入成功",
            ok_date
            and page5.locator("#startTimeStr").input_value() == "2026-01-01"
            and page5.locator("#endTimeStr").input_value() == "2026-03-31",
            f"{page5.locator('#startTimeStr').input_value()} ~ {page5.locator('#endTimeStr').input_value()}",
        )

        print("[13] 登录后“卡口令强度较低”提示")
        page6 = ctx.new_page()
        page6.set_content(
            """
<div id="pwdTip" style="position:fixed;inset:0;background:rgba(0,0,0,.3)">
  <div style="background:#fff;width:420px;margin:120px auto;padding:20px">
    <p>提示：您当前卡口令强度较低，为了您的账号安全，请修改卡口令。</p>
    <button onclick="document.getElementById('pwdTip').remove()">已了解，继续访问应用系统</button>
  </div>
</div>"""
        )
        portal.page = page6
        notice_ok = portal._dismiss_notice(page6, timeout_ms=1500)
        check("能点掉登录提示弹窗", notice_ok and page6.locator("#pwdTip").count() == 0)

        print("[13] 菜单定位（menuid=elbp001pre05）")
        menu_page = ctx.new_page()
        menu_page.set_content(MENU_HTML)
        entry = portal._first_visible(menu_page, portal._entry_selectors())
        check("按 menuid / title 定位到「信息补录」", entry is not None)
        if entry is not None:
            portal._click_menu_el(entry)
        check(
            "点击菜单会触发页面处理（JS click）",
            bool(menu_page.evaluate("() => !!window.__menuClicked")),
        )
        href = portal._entry_href(menu_page)
        check("能读到菜单的 data-href", "reUploadQuery" in href, href[:60])

        print("[13-1] 箱号表格（表头/数据分离、延迟渲染）")
        split_page = ctx.new_page()
        split_page.set_content(SPLIT_BOX_HTML)
        boxes_split = portal.read_boxes(split_page)
        check(
            "表头「箱号LOTID」+ 独立数据表 → 读到 3 个箱号",
            [b.box for b in boxes_split] == ["UB26A2518001", "UB26A2518014", "UB26A2518024"],
            str([b.box for b in boxes_split]),
        )
        check(
            "序号列对得上",
            [b.seq for b in boxes_split] == ["14", "27", "37"],
            str([b.seq for b in boxes_split]),
        )

        lazy_page = ctx.new_page()
        lazy_page.set_content(LAZY_BOX_HTML)
        boxes_lazy = portal.read_boxes(lazy_page)
        check("箱号数据延迟 1.2 秒才渲染也能等到", len(boxes_lazy) == 3, str(len(boxes_lazy)))

        print("[13-2] 附件清单 400 行一次性读取")
        import time as _time

        big_page = ctx.new_page()
        big_page.set_content(BIG_ATTACH_HTML)
        started = _time.monotonic()
        items = portal.read_attachments(big_page)
        cost = _time.monotonic() - started
        check(
            f"400 行解析正确（{cost:.2f}s）",
            len(items) == 400 and items[0].code == "A1" and items[0].seq == "2",
            str(len(items)),
        )
        check(f"400 行读取耗时 < 5 秒（{cost:.2f}s）", cost < 5.0)

        print("[13-3] 材料页不误判为列表页 / 自动切回列表标签")
        switch_page = ctx.new_page()
        switch_page.set_content(TABS_HTML)
        portal.page = switch_page
        check(
            "材料页的基础信息表不会被误当成信息补录列表",
            portal._list_ready(switch_page) is False,
        )
        switched = portal._switch_to_list_tab(switch_page)
        check("能从「图片材料提交」标签切回「信息补录」标签", switched)
        check("切换后能识别出真正的列表表", portal._list_ready(switch_page))
        root, list_table = portal._find_list_table(switch_page)
        check(
            "列表表头含「信息补录状态」",
            "信息补录状态" in "".join(portal._header_names(list_table)),
        )

        print("[13-4] 提交前重复附件自检")
        dup_page = ctx.new_page()
        dup_page.set_content(DUP_ATTACH_HTML)
        count, removed = portal.verify_seq_attachments("105", dup_page)
        check("识别并删除重复的 A1 行（保留 1 行）", (count, removed) == (2, 1), f"{count},{removed}")
        check(
            "删除后表格只剩 2 行",
            dup_page.locator("#othereciqDocTable tbody tr").count() == 2,
        )

        dup_page2 = ctx.new_page()
        dup_page2.set_content(DUP_ATTACH_HTML)
        removed_all, details = portal.dedupe_all_attachments(dup_page2)
        check(
            "整表去重：删除 1 行并记录序号/类别",
            removed_all == 1 and details and details[0][0] == "105" and details[0][1] == "A1",
            f"{removed_all} {details}",
        )

        browser.close()

        print("[14] 图片分类映射")
    fake = [
        Path("ASKXVE1G43500342_label.jpg"),
        Path("ASKXVE1G43500342_sn.jpg"),
        Path("ASKXVE1G43500342_topclose.jpg"),
        Path("ASKXVE1G43500342_topopen.jpg"),
        Path("ASKXVE1G43500342_un.jpg"),
    ]
    mapping, guessed = images.map_categories(fake, cfg["images"]["categories"])
    check("5 张：不靠猜", not guessed)
    check(
        "5 张：A1~B1 齐全",
        [mapping.get(c) for c in CATEGORY_ORDER] == fake,
        str({k: str(v) for k, v in mapping.items()}),
    )

    mixed = fake + [Path("ASKXVE1G43500342_view.jpg")]
    mapping6, guessed6 = images.map_categories(mixed, cfg["images"]["categories"])
    check(
        "6 张：多出的一类按顺序补 B2 并标记猜测",
        guessed6 and str(mapping6.get("B2", "")) == "ASKXVE1G43500342_view.jpg",
        str({k: str(v) for k, v in mapping6.items()}),
    )

    fake7 = fake[:5] + [
        Path("ASKXVE1G43500342_b2_1794374409001.jpg"),
        Path("ASKXVE1G43500342_b3_1794374409002.jpg"),
    ]
    mapping7, guessed7 = images.map_categories(fake7, cfg["images"]["categories"])
    keys7 = ["A1", "A2", "A3", "A4", "B1", "B2", "B3"]
    check(
        "7 张图映射到 A1~B3",
        not guessed7 and [mapping7.get(c) for c in keys7] == fake7[:1] + fake7[1:2] + fake7[2:3] + fake7[3:4] + fake7[4:5] + fake7[5:7],
        str({k: (v.name if isinstance(v, Path) else v) for k, v in mapping7.items()}),
    )

    print("[15] 超限压缩")
    from PIL import Image

    big = dirs["download"] / "big.jpg"
    Image.effect_noise((3000, 2000), 120).convert("RGB").save(big, "JPEG", quality=98)
    before_mb = big.stat().st_size / 1048576
    prepared, note = images.prepare_for_upload(
        big,
        {"max_file_mb": 1.0, "compress_when_mb": 0.8, "max_dimension": 2600, "jpeg_quality": 88},
        dirs["download"] / "tmp",
    )
    after_mb = prepared.stat().st_size / 1048576
    check(f"压缩生效（{before_mb:.1f}MB → {after_mb:.1f}MB）", after_mb <= 1.0, note)

    print("[16] 立即停止")
    import threading
    import time as _time

    from core import cancel

    # 16.1 停止后 sleep 必须在 ~0.2 秒内抛出
    cancel.reset()
    threading.Timer(0.2, cancel.request).start()
    started = _time.monotonic()
    stopped = False
    try:
        util.sleep(5000)
    except cancel.StopRequested:
        stopped = True
    elapsed = _time.monotonic() - started
    check(f"sleep 被立即打断（{elapsed:.2f}s）", stopped and elapsed < 1.5)

    # 16.2 stop 信号不能被 except Exception 吞掉
    caught_by_exception = False
    try:
        try:
            cancel.check()
        except Exception:  # noqa: BLE001
            caught_by_exception = True
    except cancel.StopRequested:
        pass
    check("StopRequested 不会被 except Exception 吞掉", not caught_by_exception)

    # 16.3 等待系统文件对话框时也能被立即打断（filedialog 里 cancel 是函数名，
    #      曾因同名覆盖报 'function' object has no attribute 'check'）
    from core import filedialog

    # 正式运行会在开始时预热；这里模拟同样的前置，否则首次枚举要 1~2 秒
    filedialog.warmup()

    cancel.reset()
    threading.Timer(0.2, cancel.request).start()
    started = _time.monotonic()
    interrupted = False
    try:
        filedialog.wait_dialog(5.0)
    except cancel.StopRequested:
        interrupted = True
    elapsed = _time.monotonic() - started
    check(f"文件对话框等待被立即打断（{elapsed:.2f}s）", interrupted and elapsed < 1.5)

    # 16.4 没有对话框时 choose_file 直接返回 False（不抛 AttributeError）
    cancel.reset()
    try:
        no_dialog = filedialog.choose_file(ROOT / "no-such-file.jpg", timeout=0.3)
        ok_choose = no_dialog is False
    except Exception as exc:  # noqa: BLE001
        ok_choose = False
        print("    choose_file 异常：", exc)
    check("choose_file 无对话框时安全返回", ok_choose)

    cancel.reset()

    print("[17] 浏览器版本识别")
    from core.browser import cdp_browser_major, version_text

    check("Edg/157 解析为主版本 157", cdp_browser_major("Edg/157.0.8103.51") == 157)
    check("Chrome/88 解析为主版本 88", cdp_browser_major("Chrome/88.0.4324.150") == 88)
    check("空标识返回 0", cdp_browser_major("") == 0)
    check("版本号格式化保留四段", version_text((157, 0, 4341, 60)) == "157.0.4341.60")

    print("[18] 后台模式")
    from core.browser import set_window_state
    from core.config import DEFAULTS
    from core import customs as customs_mod
    from core.filedialog import _confirm, _set_path, mute_dialog

    check("配置默认开启后台模式", DEFAULTS["browser"]["background_mode"] is True)
    check("默认不把文件框挪到屏幕外", DEFAULTS["browser"]["mute_dialog"] is False)

    class _FakeDialog:
        """没有可点按钮的假对话框：用来确认后台模式不会碰焦点/键盘。"""

        handle = 0

        def __init__(self):
            self.calls = []

        def set_focus(self):
            self.calls.append("focus")

        def type_keys(self, keys):
            self.calls.append("keys")

        def window_text(self):
            return "选择文件"

    d1 = _FakeDialog()
    r1 = _confirm(d1, background=True)
    check("后台模式不用键盘/焦点点“打开”", r1 is False and d1.calls == [])

    d2 = _FakeDialog()
    r2 = _confirm(d2)
    check("前台模式仍会聚焦 + 回车兜底", r2 is True and d2.calls == ["focus", "keys"])

    d3 = _FakeDialog()
    r3 = _confirm(d3, background=True, escalate=True)
    check("后台模式第 2 次允许退回前台手段", r3 is True and "focus" in d3.calls)

    # 前台模式也必须先用窗口消息点“打开”：真实鼠标会被盖住的窗口/DPI 缩放带偏
    from unittest.mock import patch as _mock_patch

    import core.filedialog as _fd_module

    d4 = _FakeDialog()
    with _mock_patch.object(_fd_module, "_button_hwnd", return_value=123), _mock_patch(
        "win32gui.SendMessage"
    ) as _send:
        r4 = _confirm(d4, background=False)
    check("前台模式也优先用窗口消息点“打开”", r4 is True and _send.called)
    check("窗口消息成功时不动焦点/不按键", d4.calls == [])

    class _PathDialog:
        handle = 0

        def __init__(self):
            self.calls = []

        def type_keys(self, keys):
            self.calls.append(keys)

    p = _PathDialog()
    filled = _set_path(p, r"C:\tmp\a.jpg", background=True)
    check("后台模式填路径不走键盘（不需要焦点）", filled is False and p.calls == [])

    muted = mute_dialog(_PathDialog())
    check("没有句柄时挪窗口安全返回 False", muted is False)

    from core import util as util_mod
    from core.filedialog import _restore_foreground

    check("能读到用户空闲时长", isinstance(util_mod.user_idle_ms(), int))
    check("空闲阈值 0 时立即通过", util_mod.wait_user_idle(0) is True)
    check("没有目标窗口时不乱动前台", _restore_foreground(0) is False)

    class _FakePage:
        class context:
            @staticmethod
            def new_cdp_session(page):
                raise RuntimeError("no cdp")

        def title(self):
            return "不存在的窗口标题-后台模式测试"

    result = set_window_state(_FakePage(), "minimized")
    check("窗口最小化在无 CDP 时安全降级", isinstance(result, bool))

    portal = customs_mod.CustomsPortal(None, {"browser": {"background_mode": True}}, log, None)
    check("后台模式从配置读取", portal.background is True)
    portal._restore_window = lambda page: True
    portal._bg_dialog_fallback(None, "a.jpg")
    check(
        "文件框缺失一次就改为前台运行",
        portal.background is False and portal.cfg["browser"]["background_mode"] is False,
    )
    portal._bg_dialog_fallback(None, "b.jpg")
    check("已在前台时再次缺失不重复改配置", portal.background is False)

    print("[19] 收尾清理浏览器缓存")
    from core.browser import BrowserSession

    check("配置默认在结束后清缓存", DEFAULTS["browser"]["clear_cache_on_finish"] is True)

    class _FakeCdp:
        def __init__(self, fail=False):
            self.sent = []
            self.detached = False
            self.fail = fail

        def send(self, method, params=None):
            if self.fail:
                raise RuntimeError("cdp 已断开")
            self.sent.append(method)

        def detach(self):
            self.detached = True

    class _FakeBrowser:
        def __init__(self, session):
            self.session = session

        def new_browser_cdp_session(self):
            return self.session

    cdp = _FakeCdp()
    sess = BrowserSession({"browser": {}})
    sess.browser = _FakeBrowser(cdp)
    ok_cache = sess.clear_cache()
    check("结束后清缓存成功", ok_cache is True)
    check("只清缓存不清 Cookie", cdp.sent == ["Network.clearBrowserCache"])
    check("清完断开临时 CDP 会话", cdp.detached is True)

    bad = _FakeCdp(fail=True)
    sess_bad = BrowserSession({"browser": {}})
    sess_bad.browser = _FakeBrowser(bad)
    check("清缓存失败时安全返回", sess_bad.clear_cache() is False)

    check("没有浏览器时不报错", BrowserSession({"browser": {}}).clear_cache() is False)
    check("失败原因可用于日志", sess_bad.cache_error != "")

    print("[19-1] 页面级 CDP 清缓存（浏览器级会话没有 Network 域）")

    class _FakePage:
        def __init__(self, cdp):
            self.context = self

        def new_cdp_session(self, page=None):
            return self.page_cdp

    page_cdp = _FakeCdp()
    page = _FakePage(page_cdp)
    page.page_cdp = page_cdp

    class _FakeContext:
        def __init__(self, target):
            self.pages = [target]

    browser_cdp = _FakeCdp()
    sess_page = BrowserSession({"browser": {}})
    sess_page.context = _FakeContext(page)
    sess_page.browser = _FakeBrowser(browser_cdp)
    check("优先用页面级会话清缓存", sess_page.clear_cache() is True)
    check("页面级会话发出的指令正确", page_cdp.sent == ["Network.clearBrowserCache"])
    check("不再走浏览器级会话", browser_cdp.sent == [])

    print("[19-2] 后台模式要认“跟着最小化窗口一起隐藏”的文件框")
    import core.filedialog as fd_mod

    seen = {}
    real_wait = fd_mod.wait_dialog

    def _fake_wait(timeout=20.0, quiet=False, allow_hidden=False):
        seen["allow_hidden"] = allow_hidden
        seen["quiet"] = quiet
        return None

    fd_mod.wait_dialog = _fake_wait
    try:
        fd_mod.choose_file("x.jpg", timeout=0.1, background=True)
        check("后台+正常显示：仍查找隐藏框", seen.get("allow_hidden") is True and seen.get("quiet") is True)
        fd_mod.choose_file("x.jpg", timeout=0.1, background=True, mute=True)
        check("挪屏外模式同样查找隐藏框", seen.get("allow_hidden") is True)
        fd_mod.choose_file("x.jpg", timeout=0.1, background=False)
        check("前台模式也认隐藏框（窗口可能被最小化）", seen.get("allow_hidden") is True)
    finally:
        fd_mod.wait_dialog = real_wait

    print("[20] 管理员权限文件框助手")
    import json as _json
    import socket as _socket
    import threading as _th
    from core import dialog_helper as dh

    check("助手模块可加载", hasattr(dh, "run_helper") and hasattr(dh, "fill"))
    real_info = filedialog._process_info
    try:
        filedialog._process_info = (
            lambda hwnd: "pid=1 exe=CNEPortPub.WebSocketServer.exe elevated=1 self_elevated=0"
        )
        check("检测到 elevated=1", filedialog._needs_admin(1) is True)
        filedialog._process_info = lambda hwnd: "pid=1 exe=chrome.exe elevated=0 self_elevated=0"
        check("普通进程不需要助手", filedialog._needs_admin(1) is False)
        filedialog._process_info = lambda hwnd: "pid=1 open_failed=5 self_elevated=0"
        check("打不开进程（UIPI）也需要助手", filedialog._needs_admin(1) is True)
    finally:
        filedialog._process_info = real_info

    left, right = _socket.socketpair()
    fake = dh.HelperClient()
    fake.sock = left

    def _fake_helper():
        request = _json.loads(dh._readline(right, 5).decode("utf-8") or "{}")
        dh._send(right, {"ok": request.get("op") == "fill", "error": ""})

    thread = _th.Thread(target=_fake_helper, daemon=True)
    thread.start()
    ok_fill, err_fill = fake.fill(12345, r"C:\tmp\a.jpg", True)
    thread.join(timeout=5)
    check("助手协议：fill 往返正常", ok_fill is True and err_fill == "")
    fake.sock.close()
    right.close()

    print("[21] 图片地址（主 8080，备选 9090）")
    import urllib.parse as _urlparse

    from core.config import DEFAULTS as _DEFAULTS

    _base = _DEFAULTS["sci"]["image_base_url"]
    _fallback = _DEFAULTS["sci"]["image_base_url_fallback"]
    check("主地址是 8080/images/customs-check/", _base == "http://10.3.5.83:8080/images/customs-check/")
    check("备选地址是 9090/customs-check/", _fallback == "http://10.3.5.83:9090/customs-check/")
    check(
        "主地址箱号目录拼接正确",
        _urlparse.urljoin(_base, "229023648523/")
        == "http://10.3.5.83:8080/images/customs-check/229023648523/",
    )
    check(
        "备选地址箱号目录拼接正确",
        _urlparse.urljoin(_fallback, "229023648523/")
        == "http://10.3.5.83:9090/customs-check/229023648523/",
    )
    check(
        "带序列号的文件链接正确",
        _urlparse.urljoin(_fallback + "229023648523/", "229023648523_label_1794673075258.jpg")
        == "http://10.3.5.83:9090/customs-check/229023648523/229023648523_label_1794673075258.jpg",
    )

    print("[21-1] 旧配置自动纠正（9090 只能是备选）")
    from core.sci import SciClient as _Sci

    _old = _Sci({"sci": {"image_base_url": "http://10.3.5.83:9090/customs-check/"}}, log)
    check(
        "旧配置把 9090 当主地址时自动改成 8080 主 / 9090 备",
        _old.base_url == "http://10.3.5.83:8080/images/customs-check/"
        and _old.fallback_url == "http://10.3.5.83:9090/customs-check/",
        f"{_old.base_url} | {_old.fallback_url}",
    )
    _nofb = _Sci({"sci": {"image_base_url": "http://10.3.5.83:8080/images/customs-check/"}}, log)
    check(
        "缺少备选地址时自动补默认备选",
        _nofb.fallback_url == "http://10.3.5.83:9090/customs-check/",
        _nofb.fallback_url,
    )

    print("[21-2] 提交错误分类")
    from core.pipeline import Runner as _Runner

    _r = _Runner.__new__(_Runner)
    _msg404 = (
        "提交未完成：上传失败：(2026120414514359997731.jpg-异常(Exception):"
        "远程服务器返回错误:(404)未找到。)"
    )
    check("服务器 404 视为可重试", _r._is_transient_submit_error(_msg404) is True)
    check("服务器 404 不当作读卡问题", _r._is_card_error(_msg404) is False)
    check("读卡错误仍按卡片处理", _r._is_card_error("智能卡 51050 加签失败") is True)

    print("[22] ED 箱号 → MES 真实条码")
    from core import secret as _secret
    from core.mes import MesError as _MesError
    from core.mes import MesResolver as _MesResolver
    from core.mes import is_ed_box as _is_ed, to_image_sn as _to_image

    check("ED 开头识别", _is_ed("ED26B001523") is True)
    check("小写 ed 也算", _is_ed("ed26b001523") is True)
    check("普通箱号不查 MES", _is_ed("229023729838") is False)
    check(
        "真实条码 > 转 gt",
        _to_image("[)>06SED26B0015231P82041006") == "[)gt06SED26B0015231P82041006",
        _to_image("[)>06SED26B0015231P82041006"),
    )
    _blob = _secret.encrypt("test-password")
    check("敏感字段加密往返", _secret.decrypt(_blob) == "test-password")
    check("兼容明文配置", _secret.decrypt("plain-pwd") == "plain-pwd")
    check(
        "代码默认值不含 MES 密码",
        not str(_DEFAULTS["mes"].get("password_enc") or "").strip(),
    )
    check(
        "代码默认值不含校验接口 Key",
        not str(_DEFAULTS["sci"].get("api_key") or "").strip(),
    )
    _off = _MesResolver({"mes": {"enabled": False}})
    try:
        _off.resolve("ED26B001523")
        check("关闭 MES 时明确报错", False)
    except _MesError as exc:
        check("关闭 MES 时明确报错", "enabled=false" in str(exc), str(exc)[:60])

    print("[23] 启动入口（--mes-test 不触发 UnboundLocalError）")
    import sys as _sys
    from unittest.mock import patch as _patch

    import app as _app

    _old_argv = _sys.argv
    _code = None
    try:
        _sys.argv = ["app.py", "--mes-test", "ED1"]
        with _patch("core.mes.MesResolver.resolve", return_value="[)>06SED1"):
            try:
                _app.main()
            except SystemExit as exc:
                _code = exc.code
    finally:
        _sys.argv = _old_argv
    check("--mes-test 正常退出", _code == 0, str(_code))

    log.close()

    # 清理测试产物，避免污染正式日志/下载目录
    import shutil

    for name in ("tmp",):
        shutil.rmtree(dirs["download"] / name, ignore_errors=True)
    for name in ("big.jpg", "test_sample.jpg"):
        try:
            (dirs["download"] / name).unlink()
        except OSError:
            pass
    for pattern in ("mock-*.jsonl", "mock-*.log", "mock-*.csv"):
        for path in dirs["log"].glob(pattern):
            try:
                path.unlink()
            except OSError:
                pass

    print()
    if failures:
        print(f"失败 {len(failures)} 项：{failures}")
        return 1
    print("全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
