/* 出口锂电包装 · 云端图片批量上传 —— 前端逻辑（无框架，轮询后台状态） */

const $ = (sel) => document.querySelector(sel);

const LEVEL_TEXT = { info: "信息", step: "步骤", ok: "成功", warn: "警告", error: "失败" };
const MAX_ROWS = 1500;

const app = {
  after: 0,
  runId: "",
  live: true,
  running: false,
  rows: [],
  historyRun: "",
  timer: null,
  bgInit: false,
};

/* ------------------------------------------------------------------ */
async function api(path, options) {
  const resp = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, options || {}));
  const text = await resp.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch (e) {
    data = { ok: false, message: text };
  }
  if (!resp.ok && data.message === undefined) data.message = `HTTP ${resp.status}`;
  return data;
}

function esc(value) {
  return String(value === undefined || value === null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/* ------------------------------------------------------------------ */
/* 轮询状态                                                            */
/* ------------------------------------------------------------------ */
async function tick() {
  try {
    const st = await api(`/api/state?after=${app.after}`);
    render(st);
  } catch (err) {
    $("#stage").textContent = "与后台程序失联";
    $("#message").textContent = "请确认 python app.py 仍在运行";
  }
  clearTimeout(app.timer);
  app.timer = setTimeout(tick, 900);
}

function render(st) {
  app.running = !!st.running;

  // 首次拿到配置时，用保存的“后台运行”勾选状态
  if (app.bgInit !== true) {
    app.bgInit = true;
    const box = $("#bgMode");
    if (box) box.checked = st.background_mode !== false;
  }

  // 新的运行：重置日志视图
  if (st.run_id && st.run_id !== app.runId) {
    app.runId = st.run_id;
    app.after = 0;
    if (app.live) {
      app.rows = [];
      renderRows();
    }
  }

  const badge = $("#statusBadge");
  badge.className = "badge";
  if (st.need_user) {
    badge.classList.add("badge-waiting");
    badge.textContent = "等待人工";
  } else if (st.running) {
    badge.classList.add("badge-running");
    badge.textContent = "运行中";
  } else if (st.stage === "出错") {
    badge.classList.add("badge-error");
    badge.textContent = "出错";
  } else {
    badge.classList.add("badge-idle");
    badge.textContent = st.stage || "空闲";
  }

  $("#runId").textContent = st.run_id ? `运行号 ${st.run_id}` : "未开始";
  $("#stage").textContent = st.stage || "空闲";
  $("#message").textContent = st.message || "";

  const cur = st.current || {};
  const parts = [];
  if (cur.record) parts.push(cur.record);
  if (cur.box) parts.push(`箱号 ${cur.box}`);
  if (cur.code) parts.push(cur.code);
  if (cur.file) parts.push(cur.file);
  $("#current").textContent = parts.length ? parts.join(" · ") : "—";

  const banner = $("#userBanner");
  if (st.need_user) {
    banner.classList.remove("hidden");
    $("#userReason").textContent = st.need_user;
  } else {
    banner.classList.add("hidden");
  }

  const c = st.counters || {};
  $("#statRecords").textContent = `${c.records_done || 0} / ${c.records || 0}`;
  $("#statBoxes").textContent = `${c.boxes_done || 0} / ${c.boxes || 0}`;
  $("#statUploaded").textContent = c.uploaded || 0;
  $("#statSkipped").textContent = c.skipped || 0;
  $("#statFailed").textContent = c.failed || 0;

  $("#btnStart").disabled = app.running;
  $("#btnStop").disabled = !app.running;

  $("#paths").textContent = st.log_dir ? `日志目录：${st.log_dir}` : "";

  if (app.live && st.events && st.events.length) {
    for (const rec of st.events) pushRow(rec);
    app.after = st.events[st.events.length - 1].id;
    renderRows();
  }
}

/* ------------------------------------------------------------------ */
/* 日志渲染                                                            */
/* ------------------------------------------------------------------ */
function pushRow(rec) {
  app.rows.push(rec);
  if (app.rows.length > MAX_ROWS) app.rows = app.rows.slice(-MAX_ROWS);
}

function currentFilter() {
  return $("#levelFilter").value;
}

function buildRow(rec) {
  const tr = document.createElement("tr");
  const level = rec.level || "info";
  const extraKeys = ["record", "batch", "notice", "box", "seq", "code", "file", "verdict"];
  const extras = extraKeys
    .filter((k) => rec[k])
    .map((k) => `${k === "file" ? "" : k + "="}${rec[k]}`)
    .join(" ");
  tr.innerHTML =
    `<td class="col-time">${esc(rec.ts || rec.time || "")}</td>` +
    `<td class="col-level"><span class="lv lv-${esc(level)}">${esc(LEVEL_TEXT[level] || level)}</span></td>` +
    `<td class="col-stage">${esc(rec.stage || "")}</td>` +
    `<td>${esc(rec.message || "")}${extras ? `<span class="msg-extra">${esc(extras)}</span>` : ""}</td>`;
  if (level === "error") tr.style.background = "#fff7f7";
  return tr;
}

function renderRows() {
  const body = $("#logBody");
  const filter = currentFilter();
  const rows = filter ? app.rows.filter((r) => r.level === filter) : app.rows;
  const frag = document.createDocumentFragment();
  for (const rec of rows) frag.appendChild(buildRow(rec));
  body.innerHTML = "";
  body.appendChild(frag);
  $("#logEmpty").classList.toggle("hidden", rows.length > 0);
  $("#logCount").textContent = `${rows.length} 条${filter ? "（已筛选）" : ""}`;

  if ($("#autoScroll").checked) {
    const wrap = $("#logWrap");
    wrap.scrollTop = wrap.scrollHeight;
  }
}

/* ------------------------------------------------------------------ */
/* 历史运行                                                            */
/* ------------------------------------------------------------------ */
async function loadRuns() {
  try {
    const data = await api("/api/runs");
    const select = $("#runSelect");
    const keep = select.value;
    select.innerHTML = '<option value="">历史运行…</option>';
    for (const run of data.runs || []) {
      const opt = document.createElement("option");
      opt.value = run.run_id;
      opt.textContent = `${run.created} · ${run.events}条 · 失败${run.errors}`;
      select.appendChild(opt);
    }
    if (keep) select.value = keep;
  } catch (e) {
    /* ignore */
  }
}

async function showHistory() {
  const runId = $("#runSelect").value;
  if (!runId) return;
  const data = await api(`/api/runs/${encodeURIComponent(runId)}`);
  if (!data.ok) {
    alert(data.message || "读取失败");
    return;
  }
  app.live = false;
  app.historyRun = runId;
  app.rows = data.records || [];
  renderRows();
  $("#logMode").textContent = "历史";
  $("#logMode").classList.add("history");
  $("#btnBackLive").classList.remove("hidden");
  $("#btnDownloadRun").classList.remove("hidden");
}

function backToLive() {
  app.live = true;
  app.historyRun = "";
  app.rows = [];
  app.after = 0;
  renderRows();
  $("#logMode").textContent = "实时";
  $("#logMode").classList.remove("history");
  $("#btnBackLive").classList.add("hidden");
  $("#btnDownloadRun").classList.add("hidden");
}

/* ------------------------------------------------------------------ */
/* 事件绑定                                                            */
/* ------------------------------------------------------------------ */
$("#btnStart").addEventListener("click", async () => {
  const batchNo = ($("#batchNo").value || "").trim();
  const ok = confirm(
    (batchNo
      ? `即将处理生产批次号「${batchNo}」的暂存记录：程序会先自检环境，然后自动提交图片材料。\n\n确定继续？`
      : "即将开始上传：程序会先自检环境（浏览器/海关/云端接口），然后自动勾选暂存批次并把云端图片写入“随附单据”。\n\n确定继续？")
  );
  if (!ok) return;
  backToLive();
  const data = await api("/api/start", {
    method: "POST",
    body: JSON.stringify({
      dry_run: false,
      max_records: 0,
      batch_no: batchNo,
      background: !!($("#bgMode") && $("#bgMode").checked),
    }),
  });
  if (!data.ok) alert(data.message || "启动失败");
  else await loadRuns();
});

$("#btnStop").addEventListener("click", async () => {
  if (!confirm("确定要立即停止吗？\n\n程序会马上中断所有操作（包括正在等待的文件对话框）；正在上传的那一箱如果已经开始加签，可能已部分提交，重跑时会自动跳过已传好的部分。")) return;
  $("#btnStop").disabled = true;
  $("#stage").textContent = "正在停止";
  $("#message").textContent = "已发送停止指令，正在中断…";
  await api("/api/stop", { method: "POST" });
});

$("#btnResume").addEventListener("click", async () => {
  await api("/api/resume", { method: "POST" });
});

$("#btnOpenLogs").addEventListener("click", async () => {
  const data = await api("/api/open-logs", { method: "POST" });
  if (!data.ok) alert(data.message || "打不开目录");
});

$("#btnLoadRun").addEventListener("click", showHistory);
$("#btnBackLive").addEventListener("click", backToLive);
$("#btnDownloadRun").addEventListener("click", () => {
  if (!app.historyRun) return;
  window.location.href = `/api/runs/${encodeURIComponent(app.historyRun)}/download`;
});
$("#btnClear").addEventListener("click", () => {
  app.rows = [];
  renderRows();
});
$("#levelFilter").addEventListener("change", renderRows);
$("#runSelect").addEventListener("change", () => {
  if ($("#runSelect").value) showHistory();
});

/* ------------------------------------------------------------------ */
/* 通知时间（自定义日期范围）                                          */
/* ------------------------------------------------------------------ */
async function loadDateSettings() {
  try {
    const cfg = await api("/api/config");
    const c = cfg.customs || {};
    const custom = (c.time_mode || "preset") === "custom";
    $("#useDateRange").checked = custom;
    $("#dateStart").value = c.date_start || "";
    $("#dateEnd").value = c.date_end || "";
    setDateEnabled(custom);
    if (custom && c.date_start && c.date_end) {
      $("#dateHint").textContent = `查询时间：${c.date_start} 至 ${c.date_end}`;
    }
  } catch (e) {
    /* ignore */
  }
}

function setDateEnabled(on) {
  $("#dateStart").disabled = !on;
  $("#dateEnd").disabled = !on;
}

$("#useDateRange").addEventListener("change", () => setDateEnabled($("#useDateRange").checked));

$("#btnSaveDates").addEventListener("click", async () => {
  const on = $("#useDateRange").checked;
  const start = $("#dateStart").value;
  const end = $("#dateEnd").value;
  if (on && (!start || !end)) {
    alert("请先选择开始日期和结束日期（YYYY-MM-DD）");
    return;
  }
  if (on && start > end) {
    alert("开始日期不能晚于结束日期");
    return;
  }
  const data = await api("/api/config", {
    method: "POST",
    body: JSON.stringify({
      customs: {
        time_mode: on ? "custom" : "preset",
        date_start: on ? start : "",
        date_end: on ? end : "",
      },
    }),
  });
  if (data.ok) {
    $("#dateHint").textContent = on ? `查询时间：${start} 至 ${end}` : "不勾选时按“三个月”查询。";
    alert("已保存，下一次执行生效");
  } else {
    alert(data.message || "保存失败");
  }
});

/* ------------------------------------------------------------------ */
loadDateSettings();
loadRuns();
setInterval(loadRuns, 15000);
tick();
