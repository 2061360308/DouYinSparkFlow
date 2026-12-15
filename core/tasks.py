import traceback
from datetime import datetime

from utils.logger import setup_logger
from utils.config import get_config, get_userData
from core.im_sender import Sticker
from core.msg_builder import build_messages
from core.browser import get_browser
from core.douyin_im import DouyinIM, STATUS_READY, JS_LOGIN_DOM, norm
from core.session_store import SessionStore, capture_state


config = get_config()
userData = get_userData()
logger = setup_logger(level=config.get("logLevel", "Info"))


def _friend_context(friend, account_unique_id: str) -> dict:
    return {
        "friend": friend.get("display") or "",
        "remark": friend.get("remark") or "",
        "nickname": friend.get("nickname") or "",
        "douyin_id": friend.get("douyin_id") or "",
        "uid": friend.get("uid") or "",
        "account_unique_id": account_unique_id,
        "unique_id": account_unique_id,
    }


def _send_one(im, friend, message) -> dict:
    if message.kind == "text":
        if not message.content:
            return {"ok": False, "safe_to_retry": False, "reason": "文本消息为空"}
        return im.type_and_send(friend, message.content)
    if message.kind == "image":
        if not message.path:
            return {"ok": False, "safe_to_retry": False, "reason": "图片路径为空"}
        return im.send_image(message.path)
    if message.kind == "video":
        from core.video_pool import is_video_source

        recipient = friend.get("display") or ""
        if message.url:
            return im.share_video_to_friend(message.url, recipient)
        if not is_video_source(message.video_type):
            return {"ok": False, "safe_to_retry": False, "reason": "请指定视频链接或选择有效的视频来源"}
        kwargs = {"source": message.video_type}
        if message.tags:
            kwargs["tags"] = list(message.tags)
        return im.share_video_to_friend("", recipient, **kwargs)
    if message.kind == "sticker":
        return im.send_sticker(
            Sticker(
                message.content,
                category=str(message.meta.get("category") or "") or None,
                accessible_name=str(message.meta.get("accessible_name") or "") or None,
                fallback_index=message.meta.get("fallback_index"),
            )
        )
    return {"ok": False, "safe_to_retry": False, "reason": f"未知消息类型：{message.kind}"}


def _send_with_retry(im, friend, message) -> dict:
    result = _send_one(im, friend, message)
    if not result.get("ok") and result.get("safe_to_retry") is True:
        try:
            if friend.get("reselect") and friend["reselect"]():
                result = _send_one(im, friend, message)
        except Exception:
            logger.warning(traceback.format_exc())
    return result


def do_user_task(browser, username, cookies, targets, unique_id='', fingerprint='', message_template=None):
    """一个账号的完整流程：门禁 → 滚动找人 → 发送 → 回执确认。

    实现委托给 `core.douyin_im.DouyinIM`：
      任务一（门禁）    DouyinIM 构造时自动完成，结论在 wait_ready() 里
      任务二（找人）    iter_find_and_select —— yield 时该会话已选中且 conv_id 已校验
      任务三（发送）    im.type_and_send —— 真实键盘事件 + HTTP/DOM 回执双确认
    拟人化节奏由 cloakbrowser 的 humanize 负责，这里不再叠加延迟。
    """
    sessions = SessionStore(unique_id, cookies, fingerprint)
    state = sessions.load()
    context = browser.new_context(**({'storage_state':state} if state else {}))
    context.set_default_navigation_timeout(
        config["browserActionTimeout"]
    )  # 导航超时（毫秒，config 已换算好）
    context.set_default_timeout(
        config["browserActionTimeout"]
    )  # 单次操作默认超时（毫秒）

    page = context.new_page()

    if state is None:
        context.add_cookies(cookies)

    im = None
    try:
        # 打开抖音网页聊天页面由库内部完成（先挂钩子再导航，顺序不可颠倒）
        # 扫描参数全部来自配置：总预算/门禁等待是秒，静默窗是毫秒（见 utils.config）
        im = DouyinIM(
            page,
            timeout=config["imScanTimeout"],
            ready_timeout=config["imReadyTimeout"],
            settle_ms=config["friendListSettleMs"],
            max_steps=config["imMaxSteps"],
        )

        res = im.wait_ready()
        if res.get("status") != STATUS_READY:
            # 终端态都要显式打印，方便从日志分辨是哪种失败
            reason = {
                "LOGGED_OUT": "未登录（没有 sessionid）",
                "EXPIRED": "登录已失效（有 sessionid 但服务端不认）",
                "LOGIN_LOST": "运行期掉登录",
                "TIMEOUT": "等待超时",
                "ERROR": "内部错误",
            }.get(res.get("status"), res.get("status"))
            logger.error(f"账号 {username} 操作前检查未通过：{reason}，跳过该账号")
            return {
                "ok": False,
                "reason": reason,
                "sent_ok": 0,
                "sent_fail": 0,
                "missing": [],
                "note": "",
            }

        logger.info(
            f"账号 {username} 门禁通过  user_id={res.get('user_id')} "
            f"nickname={res.get('nickname')} 会话列表就绪"
        )

        sent_ok = sent_fail = 0
        uncertain = []

        # 生成器：yield 出来的那一刻，对应好友的会话已经被选中
        for friend in im.iter_find_and_select(targets):
            logger.debug(f"账号 {username} 已选中好友 {friend['display']}，准备发送")
            messages = build_messages(
                template=message_template,
                context=_friend_context(friend, unique_id),
            )
            if not messages:
                logger.warning(
                    f"账号 {username} → {friend['display']} 消息模板没有生成可发送内容"
                )
                sent_fail += 1
                page.wait_for_timeout(800)
                continue

            friend_failed = False
            friend_uncertain = False
            for index, message in enumerate(messages, start=1):
                r = _send_with_retry(im, friend, message)
                if r.get("ok"):
                    logger.info(
                        f"账号 {username} → {friend['display']} 第 {index}/{len(messages)} 条"
                        f"发送成功（{message.kind} {r.get('via') or '-'} "
                        f"message_id={r.get('message_id') or '-'}）"
                    )
                elif r.get("delivery_state") == "uncertain":
                    friend_uncertain = True
                    logger.warning(
                        f"账号 {username} → {friend['display']} 第 {index}/{len(messages)} 条"
                        f"发送结果待确认（{message.kind}），为避免重复未自动重试："
                        f"{r.get('reason') or ''}"
                    )
                    break
                else:
                    friend_failed = True
                    logger.warning(
                        f"账号 {username} → {friend['display']} 第 {index}/{len(messages)} 条"
                        f"发送失败（{message.kind}）：{r.get('reason') or ''}"
                    )
                    break
                page.wait_for_timeout(500)

            if friend_failed:
                sent_fail += 1
            elif friend_uncertain:
                uncertain.append(friend["display"])
            else:
                sent_ok += 1
            # 发送完让列表状态落定，再继续滚动（发送会把该会话移到顶部）
            page.wait_for_timeout(800)

        scan = im.last_scan or {}
        logger.info(
            f"账号 {username} 扫描结束：停止原因={scan.get('stopped')} "
            f"步数={scan.get('steps')} 访问会话={scan.get('visited')} "
            f"发送成功={sent_ok} 发送失败={sent_fail} 待确认={len(uncertain)}"
        )
        if scan.get("missing"):
            # 这两句必须区分开：scanned_all=False 时"没找到"不代表"不存在"
            logger.warning(
                f"账号 {username} 未找到的目标：{scan['missing']}"
                f"（{scan.get('note')}）"
            )
        if scan.get("select_failed"):
            logger.warning(
                f"账号 {username} 找到但选中失败：{scan['select_failed']}"
            )

        folds = im.fold_groups()
        if any(v for v in folds.values() if v):
            logger.warning(
                f"账号 {username} 注意：折叠组/陌生人组里有内容 {folds}，"
                f"主列表扫不到，目标可能被折叠"
            )
        return {
            "ok": True,
            "reason": "",
            "sent_ok": sent_ok,
            "sent_fail": sent_fail,
            "sent_uncertain": len(uncertain),
            "uncertain": uncertain,
            "missing": list(scan.get("missing") or []),
            "note": scan.get("note") or "",
        }
    finally:
        if im is not None and im.ready:
            try:
                dom = page.evaluate(JS_LOGIN_DOM)
                if dom.get('hasChatRoot') and not dom.get('loginVisible'):
                    sessions.save(capture_state(context))
            except Exception:
                logger.warning('登录状态保存失败，请检查数据目录权限')
        if im is not None:
            try:
                im.detach()
            except Exception:
                pass
        context.close()


def runTasks():
    """跑一轮所有账号的任务。

    返回进程退出码：任一账号门禁失败或抛异常 → 1，否则 0。
    「部分好友没找到 / 发送失败」不计入整体失败（可能只是改名），只记日志。
    调度器靠这个退出码判断「今天是否算成功执行」。
    """
    logger.info("开始执行任务")
    if not userData:
        logger.error("没有可执行的账号任务，请检查 TASKS 和 COOKIES_* 配置")
        return 1
    logger.debug(f"当前配置如下：")
    logger.debug(f"消息模板: {config.get('messageTemplate', '未找到消息模板')}")
    for user in userData:
        logger.debug(
            f"用户: {user.get('username', '未知用户')}, 目标好友: {user['targets']}"
        )

    failed = 0
    results: list = []
    for user in userData:
        cookies = user["cookies"]
        # 归一化只在这里做（配置读取端不做）：DouyinIM._match 内部也用同一套 norm，
        # 两边都归过才谈得上相等，否则配置里的「Ｌｕ瞳」永远匹配不上页面上的「Lu瞳」。
        # 同时丢掉归一后变空的项：空串留在剩余名单里扣不掉，会一直空转到底。
        targets = [t for t in map(norm, user["targets"]) if t]
        username = user.get("username", "未知用户")
        fingerprint = user.get("fingerprint", None)
        logger.info(f"开始处理账号 {username}")
        browser = None
        try:
            browser = get_browser(fingerprint)
            result = do_user_task(browser, username, cookies, targets,
                                  user.get('unique_id', ''), fingerprint or '')
            results.append((username, result))
            if not result.get("ok"):
                failed += 1
                logger.error(f"账号 {username} 任务失败")
            else:
                logger.info(f"账号 {username} 任务完成")
        except Exception:
            failed += 1
            results.append(
                (
                    username,
                    {
                        "ok": False,
                        "reason": "任务异常",
                        "sent_ok": 0,
                        "sent_fail": 0,
                        "missing": [],
                        "note": "",
                    },
                )
            )
            logger.error(f"账号 {username} 任务异常：\n{traceback.format_exc()}")
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    logger.warning(traceback.format_exc())

    _notify_summary(results, failed)

    if failed:
        logger.error(f"本轮共有 {failed} 个账号失败")
        return 1
    return 0


def _notify_summary(results: list, failed: int) -> None:
    """把本轮结果拼成文本，推送到用户配置的通知渠道。

    通知失败只记日志，绝不影响任务退出码 —— 调度器判断「今天是否成功」
    只看任务本身的结果。
    """
    notifications = config.get("notifications") or []
    if not notifications:
        return

    total_ok = sum(int(r.get("sent_ok") or 0) for _, r in results)
    total_fail = sum(int(r.get("sent_fail") or 0) for _, r in results)
    total_uncertain = sum(int(r.get("sent_uncertain") or 0) for _, r in results)

    lines = [f"抖音火花续期 · {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    for username, r in results:
        if r.get("ok"):
            mark = "⚠️" if r.get("sent_uncertain") else "✅"
            line = f"{mark} {username}：发送成功 {int(r.get('sent_ok') or 0)}"
            if r.get("sent_fail"):
                line += f"，失败 {int(r['sent_fail'])}"
            if r.get("sent_uncertain"):
                line += f"，待确认 {int(r['sent_uncertain'])}"
        else:
            line = f"❌ {username}：{r.get('reason') or '任务失败'}"
        lines.append(line)
        if r.get("uncertain"):
            lines.append(f"　待确认：{'、'.join(str(x) for x in r['uncertain'])}；请检查聊天记录，未自动重发")
        if r.get("missing"):
            lines.append(f"　未找到：{'、'.join(str(x) for x in r['missing'])}")
    lines.append("————————————")
    lines.append(
        f"本轮：{len(results) - failed}/{len(results)} 个账号成功，"
        f"共确认发送 {total_ok} 条，失败 {total_fail} 条，待确认 {total_uncertain} 条"
    )

    try:
        from core import notify

        for label, ok, message in notify.send_all(notifications, "\n".join(lines)):
            if ok:
                logger.info(f"通知已发送：{label}")
            else:
                logger.warning(f"通知发送失败：{label} - {message}")
    except Exception:
        logger.warning(f"通知发送异常：\n{traceback.format_exc()}")
