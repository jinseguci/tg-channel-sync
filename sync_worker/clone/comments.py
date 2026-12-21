"""频道历史评论：只向已核对的目标讨论串发送，按串保存增量进度。"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from html import escape, unescape
import re

from pyrogram import raw, utils
from pyrogram.enums import ChatType
from pyrogram.errors import FloodWait, MsgIdInvalid, PeerIdInvalid, ChannelInvalid

import database as db
from services.sync_services import execute_with_network_retry, SyncNetworkRetryExhaustedError
from ..core import get_msg_meta, get_reply_source_msg_id
from ..rich_messages.history import is_unreadable_media
from ..runtime import sync_state, SyncDeliveryPendingError, SyncMappingPersistenceError
from ..runtime.flood_wait import wait_for_flood
from ..runtime.result import SyncResult


@dataclass(frozen=True)
class CommentDestination:
    reply_id: int
    attribution: bool

    def decorate(self, message, body: str) -> str:
        if not self.attribution or getattr(message, "sticker", None):
            return body
        actor = getattr(message, "from_user", None) or getattr(message, "sender_chat", None)
        name = getattr(actor, "title", None) or " ".join(
            part for part in (getattr(actor, "first_name", None), getattr(actor, "last_name", None)) if part
        )
        name = " ".join(name.split())[:96] or "匿名"
        date = getattr(message, "date", None)
        stamp = date.astimezone().strftime(" · %Y-%m-%d %H:%M %z") if date else ""
        label = f"【{name}{stamp}】"
        limit = 4096 if message.text else 1024
        plain = unescape(re.sub(r"<[^>]+>", "", body))
        # 超长评论优先保留原文，不截断正文或破坏 HTML 实体。
        if len((label + "\n" + plain).encode("utf-16-le")) > limit * 2:
            return body
        return f"<b>{escape(label)}</b>\n{body}"


async def _read(action, label, msg_id=0):
    while not sync_state["stop_requested"]:
        try:
            return await execute_with_network_retry(action, action_label=label, sync_state=sync_state)
        except FloodWait as exc:
            await wait_for_flood(max(1, int(exc.value)), msg_id, sync_state)
    raise asyncio.CancelledError


class _MissingDiscussion(ValueError):
    pass


async def _discussion_root(app, channel, post_id, expected_group, *, target=False):
    # 新帖的自动转发可能晚于频道发送回包。绝不退化为向群聊直接发消息。
    peer = await _read(lambda: app.resolve_peer(channel), "解析频道", post_id)
    query = raw.functions.messages.GetDiscussionMessage(peer=peer, msg_id=post_id)
    for attempt in range(3 if target else 1):
        try:
            result = await _read(lambda: app.invoke(query), "查询帖子讨论串", post_id)
            # core.telegram.org/api/discussion：倒序，最后一条才是根。SDK 快捷方法取第一条。
            root = result.messages[-1]
            if isinstance(root, raw.types.MessageEmpty):
                raise IndexError
        except (MsgIdInvalid, IndexError) as exc:
            if not target or attempt == 2:
                raise _MissingDiscussion(f"帖子 {channel}/{post_id} 没有可用的讨论串") from exc
            await asyncio.sleep(attempt + 1)
            continue
        if utils.get_peer_id(root.peer_id) != expected_group or root.id <= 0:
            raise ValueError("讨论群与预期不一致，已阻止发送")
        return root.id


async def _load_thread(app, group, root, last_id):
    """用消息 ID 翻页，避免数字偏移在有新回复时漂移。一次仅缓存一帖的增量。"""
    peer = await _read(lambda: app.resolve_peer(group), "解析讨论群", root)
    offset = 0
    found = {}
    while not sync_state["stop_requested"]:
        query = raw.functions.messages.GetReplies(
            peer=peer, msg_id=root, offset_id=offset, offset_date=0, add_offset=0,
            limit=100, max_id=0, min_id=last_id, hash=0,
        )
        page = await _read(lambda: app.invoke(query), "读取评论", root)
        if not page.messages:
            break
        oldest = min(item.id for item in page.messages)
        if offset and oldest >= offset:
            raise RuntimeError("评论分页未前进，请稍后重试")
        for msg in await utils.parse_messages(app, page, replies=0):
            if msg.empty or msg.id <= max(root, last_id) or msg.service:
                continue
            thread = msg.reply_to_top_message_id or msg.reply_to_message_id
            if not msg.chat or msg.chat.id != group or thread != root:
                raise ValueError(f"评论 {msg.id} 不属于预期讨论串，已中止该帖评论备份")
            if getattr(msg, "has_protected_content", False):
                raise ValueError("该讨论串包含受保护的消息")
            found[msg.id] = msg
        if oldest <= max(root, last_id):
            break
        offset = oldest
    return [found[k] for k in sorted(found)]


class CommentBackup:
    def __init__(self, app, source, target, settings, delay, options):
        self.app, self.source, self.target = app, source, target
        self.settings, self.delay = settings, delay
        self.only = options.get("only", False)
        self.media = options.get("media", True)
        self.replies = options.get("replies", True)
        self.attribution = options.get("attribution", False)
        self.stats = SyncResult()
        self._publish()

    def _publish(self):
        sync_state["comments"] = asdict(self.stats)

    async def prepare(self):
        groups = []
        for label, channel in (("来源", self.source), ("目标", self.target)):
            try:
                chat = await _read(lambda: self.app.get_chat(channel), f"检查{label}频道")
            except (PeerIdInvalid, ChannelInvalid):
                # 新登录的会话可能尚未缓存私有频道的 access_hash。仅查找已加入的会话。
                async for dialog in self.app.get_dialogs():
                    if sync_state["stop_requested"]:
                        raise asyncio.CancelledError
                    if dialog.chat.id == channel:
                        break
                else:
                    raise ValueError(f"登录账号找不到{label}频道，请检查 ID 和访问权限") from None
                chat = await _read(lambda: self.app.get_chat(channel), f"检查{label}频道")
            if chat.type != ChatType.CHANNEL or chat.id != channel:
                raise ValueError(f"{label}必须是频道，不能是群组")
            linked = chat.linked_chat
            if not linked or linked.type != ChatType.SUPERGROUP:
                raise ValueError(f"{label}频道未绑定可访问的讨论群，请先绑定或关闭评论备份")
            if label == "来源" and (chat.has_protected_content or linked.has_protected_content):
                raise ValueError("来源频道或讨论群启用了内容保护，无法备份评论")
            groups.append(linked.id)
        self.src_group, self.dst_group = groups
        if self.src_group == self.dst_group or self.source == self.target:
            raise ValueError("来源和目标不能使用同一个频道或讨论群")

    async def after_post(self, group):
        # 相册的评论入口可能只在某一成员上出现；同一相册只处理一次。
        for post in group:
            info = getattr(getattr(post, "raw", None), "replies", None)
            if not getattr(info, "comments", False) or not info.replies:
                continue
            if self.only and await db.get_message_delivery(self.source, post.id, self.target):
                await db.add_log("WARNING", f"帖子 {post.id} 的正文发送结果待确认，已跳过补评论")
                return
            target_post = await db.get_target_msg_id(self.source, post.id, self.target)
            if not target_post:
                continue
            sync_state["current_text"] = f"正在检查帖子 {post.id} 的评论"
            try:
                if info.channel_id and utils.get_channel_id(info.channel_id) != self.src_group:
                    raise ValueError("该帖原讨论群与当前绑定的讨论群不一致")
                await self._copy_thread(post.id, target_post, group)
            except (SyncMappingPersistenceError, SyncDeliveryPendingError, SyncNetworkRetryExhaustedError):
                raise
            except Exception as exc:
                if sync_state["stop_requested"]:
                    raise asyncio.CancelledError from exc
                self.stats.failed_batches += 1
                await db.add_log("ERROR", f"帖子 {post.id} 的评论备份未完成：{exc}")
            finally:
                self._publish()
            break

    async def _target_root(self, target_post, group):
        try:
            return await _discussion_root(self.app, self.target, target_post, self.dst_group, target=True)
        except _MissingDiscussion:
            if len(group) < 2 or not group[0].media_group_id:
                raise

        # 旧版按回包顺序落库，映射可能指向相册内没有评论入口的成员。
        # 只检查已有映射，核对目标频道和实际相册 ID，绝不按相邻编号猜测。
        ids = set()
        for item in group:
            if item.media_group_id != group[0].media_group_id:
                continue
            if await db.get_message_delivery(self.source, item.id, self.target):
                continue
            mapped = await db.get_target_msg_id(self.source, item.id, self.target)
            if mapped:
                ids.add(mapped)
        if target_post not in ids or len(ids) < 2:
            raise _MissingDiscussion(f"目标帖 {target_post} 没有其他已确认的相册映射")
        messages = await _read(
            lambda: self.app.get_messages(self.target, message_ids=sorted(ids), replies=0),
            "核对目标相册", target_post,
        )
        members = {m.id: m for m in messages if m and not m.empty and m.id in ids
                   and m.chat and m.chat.id == self.target}
        album = getattr(members.get(target_post), "media_group_id", None)
        if not album:
            raise _MissingDiscussion(f"无法确认目标帖 {target_post} 所属相册")
        candidates = []
        for mid, member in members.items():
            if mid == target_post or member.media_group_id != album:
                continue
            info = getattr(getattr(member, "raw", None), "replies", None)
            if info and info.channel_id and utils.get_channel_id(info.channel_id) != self.dst_group:
                continue
            candidates.append((not getattr(info, "comments", False), mid))
        for _, mid in sorted(candidates):
            try:
                root = await _discussion_root(self.app, self.target, mid, self.dst_group)
            except _MissingDiscussion:
                continue
            await db.add_log("INFO", f"已定位目标相册评论入口：{target_post} → {mid}")
            return root
        raise _MissingDiscussion(f"目标相册 {target_post} 未找到可核实的讨论串，未发送评论")

    async def _copy_thread(self, post_id, target_post, group):
        from .process import group_messages

        source_root = await _discussion_root(self.app, self.source, post_id, self.src_group)
        target_root = await self._target_root(target_post, group)
        key = (self.src_group, source_root, self.dst_group, target_root)
        last_id = await db.get_comment_checkpoint(*key)
        comments = await _load_thread(self.app, self.src_group, source_root, last_id)
        if not comments and not last_id and not sync_state["stop_requested"]:
            raise ValueError("帖子显示有评论但没有读到，请确认登录账号能查看讨论群历史")
        with db.comment_thread_scope(target_root):
            # 只有连续确认的区间能推进断点。过滤、失败或待核对的消息可在下次补齐。
            contiguous = True
            deferred = set()
            for items in group_messages(comments):
                if sync_state["stop_requested"]:
                    return
                sync_state["current_text"] = f"帖子 {post_id} · 评论 {items[0].id}"
                parent = get_reply_source_msg_id(items[0], "api")
                if self.replies and parent in deferred:
                    # 父评论发送失败时，子回复应等重试，不能永远错挂在根上。
                    self.stats.failed += len(items)
                    deferred.update(msg.id for msg in items)
                    await db.add_msg_log("COMMENT_DEFERRED", f"父评论 {parent} 未成功，暂缓发送回复 {items[0].id}")
                else:
                    errors = self.stats.failed + self.stats.unmapped
                    await self._copy_group(items, source_root, target_root)
                    if self.stats.failed + self.stats.unmapped > errors:
                        deferred.update(msg.id for msg in items)
                self._publish()
                if contiguous:
                    for msg in items:
                        if not await db.is_message_synced(self.src_group, msg.id, self.dst_group):
                            contiguous = False
                            break
                    if contiguous:
                        await db.save_comment_checkpoint(*key, items[-1].id)

    async def _copy_group(self, items, source_root, target_root):
        from .process import sync_single_message, sync_media_group

        for msg in items:
            kind, setting = get_msg_meta(msg, "api")
            if (not self.media and (kind != "text" or not msg.text)) or self.settings.get(setting, "1") == "0":
                self.stats.skipped += len(items)
                return
            if is_unreadable_media(msg) or (kind == "text" and not msg.text):
                self.stats.failed += len(items)
                await db.add_msg_log("COMMENT_UNSUPPORTED", f"评论 {msg.id} 的消息类型暂不支持，未发送")
                return

        reply_id = target_root
        parent = get_reply_source_msg_id(items[0], "api")
        if self.replies and parent and parent != source_root:
            mapped = await db.get_target_msg_id(self.src_group, parent, self.dst_group)
            if mapped:
                reply_id = mapped
            else:
                await db.add_msg_log("COMMENT_REPLY_ROOT", f"评论 {items[0].id} 的父评论 {parent} 未备份，改为回复帖子")
        destination = CommentDestination(reply_id, self.attribution)
        args = ("api", "user", self.app, None, self.src_group, self.dst_group)
        if len(items) > 1:
            await sync_media_group(*args, items, self.delay, False, comment=destination, outcome=self.stats)
        else:
            result = await sync_single_message(*args, items[0], self.delay, False, comment=destination)
            if result != "stopped":
                self.stats.record(result)
