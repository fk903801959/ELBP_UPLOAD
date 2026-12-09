"""批量上传调度：批次 → 箱号 → 云端取图 → 随附单据上传 → 日志。"""

from __future__ import annotations

import copy
import json
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

from . import cancel, images, util
from .applog import RunLogger
from .browser import BrowserSession, BrowserUnavailable
from .cancel import StopRequested
from .config import ensure_dirs, load_config
from .customs import CATEGORY_ORDER, CustomsPortal, CustomsError, Record
from .envcheck import EnvError, run as envcheck_run
from .mes import MesError, MesResolver, is_ed_box, to_image_sn
from .sci import SciClient, SciError


class Runner:
    """后台任务 + 前端可查询的状态机。"""

    def __init__(self) -> None:
        self.cfg = load_config()
        self.dirs = ensure_dirs(self.cfg)
        self.log = RunLogger(self.dirs["log"])
        self.lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._pending_snapshot = False
        self.dry_run = False
        self.batch_no = ""
        self.active_page = None
        self.mes = None
        self.state: dict = {
            "running": False,
            "stage": "空闲",
            "message": "尚未开始",
            "hint": "",
            "need_user": "",
            "run_id": "",
            "dry_run": False,
            "started_at": "",
            "finished_at": "",
            "error": "",
            "current": {"record": "", "box": "", "code": "", "file": ""},
            "counters": {
                "records": 0,
                "records_done": 0,
                "boxes": 0,
                "boxes_done": 0,
                "uploaded": 0,
                "skipped": 0,
                "failed": 0,
            },
        }

    # ================================================================== #
    # 状态
    # ================================================================== #
    def snapshot_state(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.state)

    def _set(self, **kwargs) -> None:
        with self.lock:
            self.state.update(kwargs)

    def _bump(self, key: str, delta: int = 1) -> None:
        with self.lock:
            self.state["counters"][key] = int(self.state["counters"].get(key, 0)) + delta

    def _current(self, **kwargs) -> None:
        with self.lock:
            self.state["current"].update(kwargs)

    # ================================================================== #
    # 给业务模块用的控制接口
    # ================================================================== #
    def stage(self, text: str) -> None:
        self._set(stage=text)

    def note(self, text: str) -> None:
        self._set(message=text)

    def checkpoint(self) -> None:
        util.check_stop()
        if self._pending_snapshot and self.active_page is not None:
            self._pending_snapshot = False
            self.snapshot(self.active_page, "manual")

    def ask_user(self, reason: str) -> None:
        """暂停，等用户在前端点“继续”。"""
        self._set(need_user=reason, stage="等待人工操作", hint="完成浏览器里的操作后，点击“继续执行”")
        self.log.warn("等待人工", reason.replace("\n", " "))
        # 后台模式：需要用户操作时先把窗口还原，否则最小化着人找不到
        bg = bool(self.cfg["browser"].get("background_mode"))
        if bg and self.active_page is not None:
            try:
                from .browser import set_window_state

                set_window_state(self.active_page, "normal")
            except Exception:
                pass
        # 提醒：切到操作界面标签 + 响一声，避免用户不知道程序在等他
        try:
            from .browser import focus_ui_tab

            focus_ui_tab(self.cfg)
        except Exception:
            pass
        try:
            import winsound

            winsound.MessageBeep()
        except Exception:
            pass
        self._resume.clear()
        while not self._stop.is_set():
            if self._resume.wait(0.5):
                break
        self._set(need_user="", hint="")
        self.checkpoint()
        self.log.info("等待人工", "已继续")
        if self.cfg["browser"].get("background_mode") and self.active_page is not None:
            try:
                from .browser import set_window_state

                set_window_state(self.active_page, "minimized")
            except Exception:
                pass

    def snapshot(self, page, prefix: str) -> Optional[Path]:
        folder = util.dump_snapshot(page, self.dirs["snapshot"], prefix)
        if folder:
            self.log.warn("页面快照", f"已保存页面结构：{folder}")
        return folder

    def request_snapshot(self) -> None:
        self._pending_snapshot = True
        if not self.state["running"] and self.active_page is not None:
            self._pending_snapshot = False
            self.snapshot(self.active_page, "manual")

    # ================================================================== #
    # 启动 / 停止
    # ================================================================== #
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, *, dry_run: bool = False, max_records: int = 0, batch_no: str = "",
              background: bool = False) -> None:
        with self.lock:
            if self.running:
                raise RuntimeError("任务正在运行，请先停止。")
            self.cfg = load_config()
            self.cfg["browser"]["background_mode"] = bool(background)
            self.dirs = ensure_dirs(self.cfg)
            self.log = RunLogger(self.dirs["log"])
            self.batch_no = (batch_no or "").strip()
            cancel.reset()
            self._stop.clear()
            self._resume.clear()
            self._pending_snapshot = False
            self.state.update(
                {
                    "running": True,
                    "stage": "启动中",
                    "message": "正在连接浏览器…",
                    "hint": "",
                    "need_user": "",
                    "run_id": "",
                    "dry_run": dry_run,
                    "background": bool(background),
                    "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "finished_at": "",
                    "error": "",
                    "current": {"record": "", "box": "", "code": "", "file": ""},
                    "counters": {
                        "records": 0,
                        "records_done": 0,
                        "boxes": 0,
                        "boxes_done": 0,
                        "uploaded": 0,
                        "skipped": 0,
                        "failed": 0,
                    },
                }
            )
            self.dry_run = dry_run
            self._thread = threading.Thread(
                target=self._run, args=(dry_run, int(max_records or 0)), daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        """立即停止：先把全局信号打上，正在 sleep/轮询的地方会在 100ms 内抛出。"""
        cancel.request()
        self._stop.set()
        self._resume.set()
        if self.running:
            self._set(stage="正在停止", message="已收到停止指令，正在中断当前操作…")
        # 若此刻正停在一个系统“选择文件”对话框上，顺手关掉，别让浏览器被卡住
        try:
            from . import filedialog

            filedialog.cancel_now()
        except Exception:
            pass

    def resume(self) -> None:
        self._resume.set()

    # ================================================================== #
    # 主流程
    # ================================================================== #
    CARD_SUBMIT_WORDS = (
        "智能卡",
        "读卡",
        "卡内数据",
        "卡片",
        "51050",
        "加签",
        "证书",
        "读卡器",
        "USB",
    )
    SERVER_SUBMIT_WORDS = (
        "远程服务器",
        "404",
        "未找到",
        "500",
        "502",
        "503",
        "504",
        "超时",
        "网络",
        "连接失败",
    )
    TRANSIENT_SUBMIT_WORDS = CARD_SUBMIT_WORDS + SERVER_SUBMIT_WORDS

    def _is_transient_submit_error(self, message: str) -> bool:
        text = message or ""
        return any(word in text for word in self.TRANSIENT_SUBMIT_WORDS)

    def _is_card_error(self, message: str) -> bool:
        text = message or ""
        return any(word in text for word in self.CARD_SUBMIT_WORDS)

    def _run(self, dry_run: bool, max_records: int) -> None:
        run_id = self.log.new_run("run")
        self._set(run_id=run_id)
        self.log.step("启动", f"运行编号 {run_id}，演练模式：{'是' if dry_run else '否'}")
        try:
            from . import dialog_helper

            dialog_helper.set_logger(self.log)
        except Exception:
            pass
        try:
            import ctypes

            if ctypes.windll.shell32.IsUserAnAdmin():
                self.log.warn(
                    "环境",
                    "当前以管理员身份运行。新版不需要这样做：请用普通权限双击运行，"
                    "遇到管理员权限的文件框会自动请求小助手。",
                )
        except Exception:
            pass
        session: Optional[BrowserSession] = None
        try:
            self.checkpoint()
            self.stage("环境检查")
            envcheck_run(self.cfg, self.log)
            self.checkpoint()
            self.log.ok("环境检查", "全部通过，开始执行")
            self._set(message="正在连接浏览器…")

            session = BrowserSession(self.cfg)
            ctx = session.start()
            if session.connected_cdp:
                label = f"：{session.browser_label}" if session.browser_label else ""
                self.log.ok("浏览器", f"浏览器连接成功（接管已登录窗口{label}）")
            else:
                self.log.ok("浏览器", "浏览器已启动（独立窗口）")
            if session.cdp_error:
                self.log.warn("浏览器", session.fallback_reason)
                self.log.warn("浏览器", f"接管失败原因：{session.cdp_error[:300]}")
                self.log.warn(
                    "浏览器",
                    "已改用独立浏览器窗口。请在弹出的新窗口里登录单一窗口（只需一次）。"
                    "如需继续使用原来的调试浏览器，请把它升级到较新版本后重新开始。",
                )
            self._set(message="正在打开海关系统…")

            customs = CustomsPortal(ctx, self.cfg, self.log, self)
            page = customs.open_entry()
            self.active_page = page
            # 预热系统窗口枚举（首次约 1~2 秒），避免第一次加图多等
            try:
                import threading as _threading

                from . import filedialog as _filedialog

                _threading.Thread(target=_filedialog.warmup, daemon=True).start()
            except Exception:
                pass
            if self.cfg["browser"].get("background_mode"):
                from .browser import set_window_state

                if set_window_state(page, "minimized"):
                    self.log.ok(
                        "后台模式",
                        "浏览器窗口已最小化，可以正常做其他事；需要输密码/继续时会自动还原窗口。",
                    )
                else:
                    self.log.warn(
                        "后台模式",
                        "浏览器窗口没能自动最小化（不影响后台操作），可手动最小化。",
                    )
            self.checkpoint()

            sci = SciClient(self.cfg, self.log, self)
            self.mes = MesResolver(self.cfg, self.log)
            found = customs.query(batch_no=self.batch_no)
            records = customs.read_records(page, only_status=self.cfg["customs"]["status_value"])
            if self.batch_no and not records:
                message = (
                    f"未查询到生产批次号「{self.batch_no}」的暂存记录"
                    f"（时间范围：近三个月），请核对批次号或日期设置。"
                )
                self.log.error("查询", message)
                self._set(stage="未找到记录", message=message)
                return
            if self.batch_no:
                self.log.info("查询", f"已指定生产批次号：{self.batch_no}")
            if self.cfg["customs"].get("max_records"):
                records = records[: int(self.cfg["customs"]["max_records"])]
            if max_records:
                records = records[:max_records]
            self._set(stage="批量处理", message=f"待处理 {len(records)} 个批次")
            self._bump("records", len(records) - self.state["counters"]["records"])
            self.log.ok("批量处理", f"查询到 {found} 条暂存记录，本次处理 {len(records)} 个批次")

            for index, record in enumerate(records, start=1):
                self.checkpoint()
                self.log.step("批次", f"[{index}/{len(records)}] 开始：{record.title}")
                self._current(record=record.title, box="", code="", file="")
                self._set(message=f"处理批次 {index}/{len(records)}：{record.title}")
                try:
                    self._process_record(customs, sci, record, index, len(records))
                except StopRequested:
                    raise
                except SciError:
                    raise
                except Exception as exc:
                    self.log.error("批次", f"{record.title} 处理失败：{exc}")
                    self.log.error("批次", traceback.format_exc(limit=4))
                    self._bump("failed")
                    try:
                        self.snapshot(customs.material_page or page, "record-failed")
                    except Exception:
                        pass
                finally:
                    self._bump("records_done")
                    if not cancel.token().is_set():
                        try:
                            customs.close_attachments()
                            customs.back_to_list()
                        except StopRequested:
                            raise
                        except Exception as exc:
                            self.log.warn("批次", f"返回列表页失败：{exc}")

            counters = self.state["counters"]
            summary = (
                f"全部完成：批次 {counters['records_done']}/{counters['records']}，"
                f"箱号 {counters['boxes_done']}/{counters['boxes']}，"
                f"上传 {counters['uploaded']}，跳过 {counters['skipped']}，失败 {counters['failed']}"
            )
            self.log.ok("结束", summary)
            self._set(message=summary, stage="已完成")

        except StopRequested:
            latency = cancel.token().elapsed()
            self.log.warn("结束", f"用户手动停止（{latency:.1f} 秒内已中断）")
            self._set(stage="已停止", message=f"任务已停止（{latency:.1f} 秒内中断）")
        except (BrowserUnavailable, CustomsError, SciError, EnvError) as exc:
            self.log.error("结束", str(exc))
            self._set(stage="出错", message=str(exc), error=str(exc))
        except Exception as exc:
            self.log.error("结束", f"未预期的错误：{exc}")
            self.log.error("结束", traceback.format_exc(limit=8))
            self._set(stage="出错", message=f"未预期的错误：{exc}", error=str(exc))
        finally:
            cancel.token().suspend()
            try:
                if self.state.get("background") and self.active_page is not None:
                    from .browser import set_window_state

                    set_window_state(self.active_page, "normal")
            except Exception:
                pass
            try:
                if (
                    session is not None
                    and session.context is not None
                    and self.cfg["browser"].get("clear_cache_on_finish", True)
                ):
                    if session.clear_cache():
                        self.log.ok("清理", "已清除浏览器缓存（不影响登录状态）")
                    else:
                        self.log.warn(
                            "清理",
                            f"浏览器缓存未能清除：{session.cache_error or '没有可用的浏览器会话'}"
                            "（不影响上传结果）",
                        )
            except Exception:
                pass
            try:
                if session is not None:
                    session.close()
            except Exception:
                pass
            try:
                from . import dialog_helper

                dialog_helper.shutdown()
            except Exception:
                pass
            try:
                if self.mes is not None:
                    self.mes.close()
            except Exception:
                pass
            try:
                self.log.close()
            except Exception:
                pass
            cancel.token().restore()
            self._set(
                running=False,
                need_user="",
                hint="",
                finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            self.active_page = None

    # ------------------------------------------------------------------ #
    def _process_record(
        self, customs: CustomsPortal, sci: SciClient, record: Record, index: int, total: int
    ) -> None:
        if not customs.select_record(record):
            # 列表可能被刷新过，重新查询一次
            self.log.warn("勾选记录", "记录不在当前列表，重新查询后重试")
            customs.query(batch_no=self.batch_no)
            if not customs.select_record(record):
                self.log.error("勾选记录", f"{record.title}：勾选失败，跳过")
                self._bump("skipped")
                return

        material = customs.submit_material(record)
        self.active_page = material
        self.checkpoint()

        boxes = customs.read_boxes(material)
        self._bump("boxes", len(boxes))
        if not boxes:
            self.log.error(
                "箱号信息",
                f"{record.title}：没有读到箱号，本批次未处理（已跳过）。"
                "若页面上确实有箱号，请把 logs/snapshots 下最新的 no-box-rows 目录发给维护人。",
            )
            self._bump("failed")
            return

        categories = self.cfg["images"].get("categories") or []
        order = [c.get("code") for c in categories if c.get("code")] or CATEGORY_ORDER

        record_dir = self.dirs["download"] / self.state["run_id"] / _safe_dir(record.notice or record.batch)
        work_dir = record_dir / "_compressed"

        # 先并发校验本批次所有箱号
        self.stage(f"校验云端判定：{record.title}")
        judgments = sci.judge_many([box.box for box in boxes])
        passed = sum(1 for j in judgments.values() if j.ok)
        self.log.info(
            "云端校验",
            f"{record.title}：{len(boxes)} 个箱号，校验 OK {passed} 个，NG/无记录 {len(boxes) - passed} 个",
        )

        # 随附单据只读一次：本批次内维护 “箱号序号 → 已上传类别”，
        # 避免每跳过一个箱号都把整张表（几百行）重新读一遍。
        done_map: dict[str, set[str]] = {}
        cache_ready = False

        def load_done_map() -> None:
            nonlocal cache_ready
            if cache_ready:
                return
            customs.open_attachments(material)
            # 先清掉历史遗留的重复附件（同一箱号同一类别多行），避免越滚越多
            try:
                removed_dups, details = customs.dedupe_all_attachments(material)
            except CustomsError:
                removed_dups, details = 0, []
            if removed_dups:
                sample = "，".join(f"序号 {seq} {code}" for seq, code in details[:5])
                self.log.warn(
                    "随附单据",
                    f"发现并删除 {removed_dups} 张重复附件（{sample}）",
                )
            for item in customs.read_attachments(material):
                if item.seq and item.code:
                    done_map.setdefault(item.seq, set()).add(item.code)
            cache_ready = True
            if done_map:
                self.log.info(
                    "随附单据",
                    f"已读取现有附件：{len(done_map)} 个箱号有上传记录（本批次只读一次）",
                )

        for box in boxes:
            self.checkpoint()
            self._current(box=box.box, code="", file="")
            self._set(message=f"[{index}/{total}] {record.title} 箱号 {box.box}")

            image_box = box.box
            real_sn = ""
            if is_ed_box(box.box):
                if self.mes is None:
                    self.mes = MesResolver(self.cfg, self.log)
                try:
                    real_sn = self.mes.resolve(box.box)
                except MesError as exc:
                    self.log.error(
                        "箱号映射",
                        f"序号 {box.seq} 箱号 {box.box}：{exc}",
                    )
                    self._bump("failed")
                    self._bump("boxes_done")
                    continue
                image_box = to_image_sn(real_sn)
                self.log.ok(
                    "箱号映射",
                    f"序号 {box.seq} 箱号 {box.box} → {real_sn}；取图用 {image_box}",
                )

            judgment = judgments.get(box.box) or sci.judge(box.box)
            if not judgment.found and real_sn:
                # 个别批次的校验接口按 MES 真实条码登记，用真实条码再查一次
                alt = sci.judge(real_sn)
                if alt.found:
                    judgment = alt
                    self.log.info(
                        "云端校验",
                        f"序号 {box.seq} 箱号 {box.box}：按真实条码 {real_sn} 查到校验记录",
                    )
            if not judgment.found:
                self.log.error(
                    "云端校验",
                    f"序号 {box.seq} 箱号 {box.box}：{judgment.message or '校验接口查不到该箱号'}",
                    notice=record.notice,
                    batch=record.batch,
                    seq=box.seq,
                    box=box.box,
                )
                self._bump("failed")
                self._bump("boxes_done")
                continue
            if not judgment.ok:
                self.log.error(
                    "云端校验",
                    f"序号 {box.seq} 箱号 {box.box}：{judgment.message or '总判 NG'}，不上传",
                    notice=record.notice,
                    batch=record.batch,
                    seq=box.seq,
                    box=box.box,
                    status=json.dumps(judgment.status, ensure_ascii=False),
                )
                self._bump("failed")
                self._bump("boxes_done")
                continue

            self.log.ok(
                "云端校验",
                f"序号 {box.seq} 箱号 {box.box}：总判 OK（"
                + "，".join(f"{k}={v}" for k, v in judgment.status.items())
                + "）",
            )

            # 先读附件清单（本批次只读一次）并比对：已传满就不下载图片、不动页面
            try:
                load_done_map()
            except CustomsError as exc:
                self.log.error("随附单据", f"{record.title}：打开随附单据失败：{exc}")
                self._bump("failed")
                return
            done_codes = done_map.setdefault(box.seq, set())

            try:
                refs = sci.list_images(image_box)
            except SciError as exc:
                self.log.error("下载图片", f"序号 {box.seq} 箱号 {box.box}：{exc}")
                self._bump("failed")
                self._bump("boxes_done")
                continue

            if not refs:
                self.log.error(
                    "下载图片",
                    f"序号 {box.seq} 箱号 {box.box}：主/备图片目录里都没有该箱号的图片",
                )
                self._bump("failed")
                self._bump("boxes_done")
                continue

            needed_codes = [c for c in order[: len(refs)]] if refs else []
            if needed_codes and all(code in done_codes for code in needed_codes):
                self.log.ok(
                    "跳过",
                    f"序号 {box.seq} 箱号 {box.box}：{len(needed_codes)} 类图片已传满，不重复上传",
                )
                self._bump("skipped")
                self._bump("boxes_done")
                continue

            files = sci.download(image_box, record_dir / _safe_dir(box.box), refs=refs)
            if not files:
                self.log.error(
                    "下载图片",
                    f"序号 {box.seq} 箱号 {box.box}：目录里有 {len(refs)} 张，但下载全部失败",
                )
                self._bump("failed")
                self._bump("boxes_done")
                continue

            # 防止把别的箱号的图片传上去：文件名里应带当前箱号（ED 箱号取图时用真实条码）
            matched = [
                f
                for f in files
                if box.box.upper() in f.name.upper() or image_box.upper() in f.name.upper()
            ]
            if not matched:
                self.log.error(
                    "下载图片",
                    f"序号 {box.seq} 箱号 {box.box}：下载到的图片文件名与箱号不一致，已跳过。"
                    f"文件：{[f.name for f in files][:3]}",
                )
                self._bump("failed")
                self._bump("boxes_done")
                continue
            if len(matched) < len(files):
                self.log.warn("下载图片", f"箱号 {box.box}：有 {len(files) - len(matched)} 个文件名不含箱号，请留意")

            # 张数决定类别数：5 张 → A1~B1；7 张 → A1~B3
            mapping, guessed = images.map_categories(files, categories)
            if guessed:
                self.log.warn(
                    "图片分类",
                    f"箱号 {box.box}：有文件未匹配到关键字，已按顺序补充类别，请复核",
                )
            box_codes = [c for c in order if isinstance(mapping.get(c), Path)]
            self.log.info(
                "图片分类",
                f"箱号 {box.box}：共 {len(files)} 张 → 需上传 {len(box_codes)} 类 {box_codes}",
            )
            if not box_codes:
                self.log.error("图片分类", f"箱号 {box.box}：没有可分派的类别，跳过")
                self._bump("failed")
                self._bump("boxes_done")
                continue

            # 清单已缓存，这里直接用
            if all(code in done_codes for code in box_codes):
                self.log.ok(
                    "跳过",
                    f"序号 {box.seq} 箱号 {box.box}：{len(box_codes)} 类图片已传满，不重复上传",
                )
                self._bump("skipped")
                self._bump("boxes_done")
                continue

            # 一个箱号为一组：先把本箱图片加入列表，再单独提交
            added: list[dict] = []
            for code in box_codes:
                self.checkpoint()
                if code in done_codes:
                    self.log.info("跳过", f"序号 {box.seq} 箱号 {box.box}：{code} 已存在")
                    continue
                path = mapping.get(code)
                if not isinstance(path, Path):
                    self.log.warn("上传", f"序号 {box.seq} 箱号 {box.box}：缺少 {code} 类别图片")
                    self._bump("failed")
                    continue

                prepared, note = images.prepare_for_upload(path, self.cfg.get("images", {}), work_dir)
                if note:
                    self.log.info("图片处理", f"{prepared.name}：{note}")
                self._current(code=code, file=prepared.name)
                self.stage(f"加入附件 {code} · 箱号 {box.box}")

                ok, message = customs.add_attachment_file(box.seq, code, prepared, material)
                self._set(message=f"{record.title} 序号{box.seq} {box.box} {code} {'已加入' if ok else '失败'}")
                if ok:
                    done_codes.add(code)
                    added.append(
                        {
                            "seq": box.seq,
                            "box": box.box,
                            "code": code,
                            "file": prepared.name,
                            "note": note,
                            "path": prepared,
                        }
                    )
                    self.log.info(
                        "加入附件",
                        f"序号 {box.seq} 箱号 {box.box} {code} {prepared.name} 已加入待上传列表",
                        notice=record.notice,
                        batch=record.batch,
                        seq=box.seq,
                        box=box.box,
                        code=code,
                        file=prepared.name,
                    )
                    if self.dry_run:
                        self.log.upload_row(
                            stage="演练",
                            notice=record.notice,
                            batch=record.batch,
                            seq=box.seq,
                            box=box.box,
                            code=code,
                            filename=prepared.name,
                            result="演练",
                            remark=message,
                        )
                        self._bump("uploaded")
                else:
                    self.log.error(
                        "加入附件",
                        f"序号 {box.seq} 箱号 {box.box} {code} {prepared.name} 加入失败：{message}",
                        notice=record.notice,
                        batch=record.batch,
                        seq=box.seq,
                        box=box.box,
                        code=code,
                        file=prepared.name,
                    )
                    self.log.upload_row(
                        stage="上传",
                        notice=record.notice,
                        batch=record.batch,
                        seq=box.seq,
                        box=box.box,
                        code=code,
                        filename=prepared.name,
                        result="失败",
                        remark=message,
                    )
                    self._bump("failed")

            # 本箱加完立即提交（按箱分批，避免几千张一次性压垮海关系统）
            if added and not self.dry_run:
                missing = [c for c in box_codes if c not in done_codes]
                if missing:
                    removed = customs.remove_pending(material, box.seq, [i["file"] for i in added])
                    for item in added:
                        self.log.upload_row(
                            stage="上传",
                            notice=record.notice,
                            batch=record.batch,
                            seq=item["seq"],
                            box=item["box"],
                            code=item["code"],
                            filename=item["file"],
                            result="失败",
                            remark=f"缺少 {','.join(missing)}，未提交",
                        )
                        done_codes.discard(item["code"])
                    self._bump("failed")
                    self.log.error(
                        "提交随附单据",
                        f"序号 {box.seq} 箱号 {box.box}：缺少 {','.join(missing)}，本箱不提交"
                        f"（已撤销 {removed} 张待传图片），重跑时会补齐",
                    )
                    self._bump("boxes_done")
                    continue

                # 提交前自检：同一箱号不允许出现重复类别/重复文件
                actual, removed_dups = customs.verify_seq_attachments(box.seq, material)
                if removed_dups:
                    self.log.warn(
                        "提交随附单据",
                        f"序号 {box.seq} 箱号 {box.box}：发现 {removed_dups} 张重复附件，已删除",
                    )
                if actual != len(done_codes):
                    self.log.error(
                        "提交随附单据",
                        f"序号 {box.seq} 箱号 {box.box}：附件行数异常"
                        f"（实际 {actual} 张，应为 {len(done_codes)} 张），本箱不提交，请人工检查",
                    )
                    self._bump("failed")
                    self._bump("boxes_done")
                    continue

                self.stage(f"提交序号 {box.seq}（{len(added)} 个附件）")
                names = "，".join(f"{i['code']}={i['file']}" for i in added[:6])
                self.log.info(
                    "提交随附单据",
                    f"序号 {box.seq} 箱号 {box.box} 待提交 {len(added)} 张：{names}"
                    + ("…" if len(added) > 6 else ""),
                )
                attempts = 0
                asked = False
                while True:
                    submitted, message = customs.submit_attachments(material)
                    if submitted or message.startswith("没有待提交"):
                        submitted = True
                        break
                    attempts += 1
                    transient = self._is_transient_submit_error(message)
                    card_issue = self._is_card_error(message)
                    max_attempts = 4 if card_issue else 2
                    if not transient or attempts >= max_attempts:
                        break
                    if card_issue and attempts >= 2 and not asked:
                        asked = True
                        self.log.warn(
                            "提交随附单据",
                            f"序号 {box.seq}：{message}；请检查读卡器/卡片",
                        )
                        self.ctl.ask_user(
                            "提交时读卡失败（可能是卡片松动、读卡器异常或 U 盾掉线）。\n"
                            "请确认电子口岸卡插好、读卡器指示灯正常，然后点击“继续执行”，"
                            "程序会重新提交这一箱。"
                        )
                    else:
                        wait_s = 2 if card_issue else 5
                        self.log.warn(
                            "提交随附单据",
                            f"序号 {box.seq}：{message}；{wait_s} 秒后自动重试"
                            f"（第 {attempts} 次）",
                        )
                        util.sleep(wait_s)
                    # 重新加入（已存在的会自动跳过），再提交一次
                    for item in added:
                        try:
                            customs.add_attachment_file(box.seq, item["code"], item["path"], material)
                        except Exception:
                            pass

                if submitted:
                    for item in added:
                        self.log.upload_row(
                            stage="上传",
                            notice=record.notice,
                            batch=record.batch,
                            seq=item["seq"],
                            box=item["box"],
                            code=item["code"],
                            filename=item["file"],
                            result="成功",
                            remark=item["note"],
                        )
                    self._bump("uploaded", len(added))
                    self.log.ok("提交随附单据", f"序号 {box.seq} 箱号 {box.box}：{message}")
                else:
                    for item in added:
                        self.log.upload_row(
                            stage="上传",
                            notice=record.notice,
                            batch=record.batch,
                            seq=item["seq"],
                            box=item["box"],
                            code=item["code"],
                            filename=item["file"],
                            result="失败",
                            remark=message,
                        )
                    self._bump("failed")
                    for item in added:
                        done_codes.discard(item["code"])
                    self.log.error(
                        "提交随附单据",
                        f"序号 {box.seq} 箱号 {box.box}：{message}（本箱 {len(added)} 个附件未提交）",
                    )
                    try:
                        self.snapshot(customs.material_page or material, "submit-failed")
                    except Exception:
                        pass
                    customs.close_attachments()
            self._bump("boxes_done")

        self.log.ok("批次", f"{record.title} 处理结束")


def _safe_dir(value: str) -> str:
    import re

    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value or "").strip().strip(".")
    return (cleaned or "unknown")[:60]
