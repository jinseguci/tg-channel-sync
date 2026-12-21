"""Offline Telegram fixtures, real Pyrofork reply parsing and isolated SQLite."""
from contextlib import ExitStack
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks
from pyrogram import raw, utils
from pyrogram.raw.core import TLObject
from pyrogram.enums import ChatType
from pyrogram.errors import BadRequest

import database as db
from storage import state, schema
from sync_worker.clone import comments, process
from web.routes import sync as route

SOURCE, TARGET, SRC_GROUP, DST_GROUP = [utils.get_channel_id(n) for n in (11, 22, 33, 44)]


def channel(channel_id, group):
    return Obj(id=channel_id, type=ChatType.CHANNEL, has_protected_content=False,
               linked_chat=Obj(id=group, type=ChatType.SUPERGROUP, has_protected_content=False))


def post(msg_id=1):
    info = raw.types.MessageReplies(comments=True, channel_id=33, replies=2, replies_pts=1)
    return Obj(id=msg_id, chat=Obj(id=SOURCE), empty=False, raw=Obj(replies=info),
               media_group_id=None, text=Obj(html="post"), caption=None)


def reply(msg_id, parent=50, root=50):
    return raw.types.Message(
        id=msg_id, peer_id=raw.types.PeerChannel(channel_id=33),
        from_id=raw.types.PeerUser(user_id=7), message=f"comment {msg_id}", date=1700000000,
        reply_to=raw.types.MessageReplyHeader(reply_to_msg_id=parent,
                                              reply_to_top_id=root if parent != root else None),
    )


def media(msg_id, album=None):
    return Obj(id=msg_id, chat=Obj(id=SRC_GROUP), text=None, caption=None,
               photo=Obj(file_id="photo"), media_group_id=album, reply_to_message_id=50,
               from_user=Obj(first_name="Name"), date=datetime(2025, 3, 12, tzinfo=timezone.utc))


async def perform(action, **kwargs):
    return await action()


class CommentTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await db.close_db()
        self.stack = ExitStack()
        temp = self.stack.enter_context(TemporaryDirectory())
        self.stack.enter_context(patch.object(state, "DB_FILE", str(Path(temp) / "test.db")))
        self.stack.enter_context(patch.object(schema, "pyrogram_user_session_base", return_value=Path(temp) / "unused", create=True))
        self.stack.enter_context(patch.dict(process.sync_state, is_syncing=False, stop_requested=False))
        await db.init_db()
        self.posts = [post()]
        self.items = [reply(51), reply(52, 51)]
        self.channels = {SOURCE: channel(SOURCE, SRC_GROUP), TARGET: channel(TARGET, DST_GROUP)}
        self.roots = {11: Obj(id=50, peer_id=raw.types.PeerChannel(channel_id=33)),
                      22: Obj(id=80, peer_id=raw.types.PeerChannel(channel_id=44))}
        self.discussions = []
        self.sent = []
        self.app = Obj(
            is_initialized=True, me=Obj(id=2), message_cache={},
            get_chat=AsyncMock(side_effect=self.channels.get),
            resolve_peer=AsyncMock(side_effect=lambda chat: raw.types.InputPeerChannel(
                channel_id=utils.get_channel_id(chat), access_hash=0)),
            invoke=AsyncMock(side_effect=self.page),
            send_message=AsyncMock(side_effect=self.send), copy_message=AsyncMock(side_effect=self.send),
        )
        for module, key, value in (
            (process.bot_engine, "pyro_user_app", self.app),
            (process.bot_engine, "aiogram_bot", Obj(get_chat=AsyncMock(return_value=Obj(username=None)))),
            (process, "get_config", lambda: {}),
            (process, "_safe_get_messages", AsyncMock(return_value=self.posts)),
            (process, "execute_with_network_retry", perform),
            (comments, "execute_with_network_retry", perform),
            (process.asyncio, "sleep", AsyncMock()),
        ):
            self.stack.enter_context(patch.object(module, key, value, create=True))

    async def asyncTearDown(self):
        await db.close_db()
        self.stack.close()

    def page(self, query):
        if isinstance(query, raw.functions.messages.GetDiscussionMessage):
            self.discussions.append((query.peer.channel_id, query.msg_id))
            root = self.roots[query.peer.channel_id]
            return Obj(messages=[Obj(id=910, peer_id=root.peer_id), root])
        assert isinstance(query, raw.functions.messages.GetReplies)
        assert query.msg_id == 50 and query.peer.channel_id == 33
        items = [m for m in self.items if query.min_id < m.id and (not query.offset_id or m.id < query.offset_id)]
        # TL decoding supplies empty vectors for optional fields, unlike bare constructors.
        page = raw.types.messages.Messages(messages=sorted(items, key=lambda m: -m.id)[:1],
                   users=[raw.types.User(id=7, first_name="<A&B>")],
                   chats=[raw.types.Channel(id=33, title="group", megagroup=True,
                                            photo=raw.types.ChatPhotoEmpty(), date=1)])
        return TLObject.read(BytesIO(page.write()))

    def send(self, **kwargs):
        self.sent.append(kwargs)
        return Obj(id=100 + len(self.sent))

    async def run_backup(self, **options):
        await process.process_master_sync("api", "user", str(SOURCE), str(TARGET), .5, 1, 2, "",
                                          comment_options=options)
        return process.sync_state["result"]

    async def test_real_reply_parsing_parent_order_and_incremental_rerun(self):
        result = await self.run_backup(attribution=True)
        self.assertEqual(result["sent"], 3, (result, await db.get_all_sys_logs()))
        self.assertEqual(result["comments"]["sent"], 2)
        self.assertEqual(process.sync_state["current"], 1)
        self.assertEqual(self.sent[0]["chat_id"], TARGET)
        self.assertIn((22, 101), self.discussions)
        self.assertEqual([s["chat_id"] for s in self.sent[1:]], [DST_GROUP, DST_GROUP])
        self.assertEqual([s["reply_to_message_id"] for s in self.sent[1:]], [80, 102])
        self.assertIn("&lt;A&amp;B&gt;", self.sent[1]["text"])
        self.assertIn("2023-", self.sent[1]["text"])
        self.assertIn("comment 51", self.sent[1]["text"])
        self.assertEqual(await db.get_comment_checkpoint(SRC_GROUP, 50, DST_GROUP, 80), 52)
        self.assertIsNone(await db.get_target_msg_id(SRC_GROUP, 51, DST_GROUP))
        self.items.append(reply(57, 52))
        result = await self.run_backup()
        self.assertEqual(result["comments"]["sent"], 1)
        self.assertEqual(self.sent[-1]["reply_to_message_id"], 103)
        self.assertEqual(self.app.invoke.await_args.args[0].min_id, 52)
        await self.run_backup()
        self.assertEqual(len(self.sent), 4)

    async def test_skipped_post_and_album_comments_are_not_duplicated(self):
        self.posts[0].media_group_id = "album"
        self.posts.append(post(2))
        self.posts[1].media_group_id = "album"
        for i in (1, 2):
            await db.save_msg_mapping(SOURCE, i, TARGET, i + 100)
        self.items = [reply(51)]
        result = await self.run_backup(replies=False)
        self.assertEqual(result["sent"], 1, result)
        self.assertEqual(len(self.discussions), 2)
        self.assertEqual(self.sent[0]["reply_to_message_id"], 80)

    async def old_album(self):
        self.posts[0].media_group_id = 7
        self.posts.append(post(2))
        self.posts[1].media_group_id = 7
        self.posts[1].raw.replies = None
        for i in (1, 2):
            await db.save_msg_mapping(SOURCE, i, TARGET, 103 - i)
        members = [post(102), post(101)]
        for member in members:
            member.chat.id = TARGET
            member.media_group_id = 42
        members[0].raw.replies = None
        members[1].raw.replies.channel_id = 44
        members[1].raw.replies.replies = 0
        self.app.get_messages = AsyncMock(return_value=members)

        def page(query):
            if isinstance(query, raw.functions.messages.GetDiscussionMessage) and query.msg_id == 102:
                raise comments.MsgIdInvalid()
            return self.page(query)

        self.app.invoke.side_effect = page
        return members

    async def test_old_album_recovers_without_reposting_or_overwriting(self):
        await self.old_album()
        # 有一条评论已发出，但任务在推进断点前停止。
        with db.comment_thread_scope(80):
            await db.save_msg_mapping(SRC_GROUP, 51, DST_GROUP, 99)
        first = await self.run_backup(only=True)
        self.assertEqual(first["sent"], 1, (first, await db.get_all_sys_logs()))
        self.assertEqual(first["comments"]["skipped"], 1)
        self.assertEqual(self.sent[0]["message_id"], 52)
        self.assertEqual(self.sent[0]["reply_to_message_id"], 99)
        self.assertEqual(self.sent[0]["chat_id"], DST_GROUP)
        self.app.get_messages.assert_awaited_once_with(TARGET, message_ids=[101, 102], replies=0)
        self.assertEqual(await db.get_target_msg_id(SOURCE, 1, TARGET), 102)
        self.assertEqual(await db.get_comment_checkpoint(SRC_GROUP, 50, DST_GROUP, 80), 52)
        self.assertEqual((await self.run_backup())["sent"], 0)
        self.assertEqual(len(self.sent), 1)

    async def test_old_album_rejects_unrelated_or_unmapped_members(self):
        members = await self.old_album()
        other = post(999)
        other.chat.id, other.media_group_id = TARGET, 42
        other.raw.replies.channel_id = 44
        members.append(other)
        for group, chat in [(43, TARGET), (42, SOURCE)]:
            members[1].media_group_id, members[1].chat.id = group, chat
            result = await self.run_backup(only=True)
            self.assertEqual(result["comments"]["failed_batches"], 1)
        self.assertFalse(self.sent)
        self.assertNotIn((22, 999), self.discussions)
        self.assertNotIn((22, 101), self.discussions)

    async def test_comments_only_no_new_posts_or_uncertain_deliveries(self):
        self.posts.append(post(2))
        await db.prepare_message_delivery(SOURCE, TARGET, [2])
        result = await self.run_backup(only=True)
        self.assertEqual(result["sent"], 0)
        self.assertEqual(result["skipped"], 2)
        self.assertTrue(await db.get_message_delivery(SOURCE, 2, TARGET))
        self.assertIsNone(await db.get_target_msg_id(SOURCE, 1, TARGET))
        self.assertFalse(self.sent)
        self.assertFalse(self.discussions)

    async def test_old_album_missing_target_root_never_posts_in_plain_group(self):
        members = await self.old_album()
        members[1].raw.replies.channel_id = 55
        result = await self.run_backup()
        self.assertEqual(result["comments"]["failed_batches"], 1)
        self.assertFalse(self.sent)

    async def test_media_filter_album_and_later_backfill(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        images = [media(53, 7), media(54, 7), media(55)]
        async def album(app, group, **kwargs):
            self.sent.append(kwargs)
            return [Obj(id=107), Obj(id=108)]
        with patch.object(comments, "_load_thread", AsyncMock(return_value=images)), \
             patch.object(process, "_copy_selected_api_media_group", album):
            result = await self.run_backup(media=False)
            self.assertEqual(result["comments"]["skipped"], 3)
            self.assertFalse(self.sent)
            result = await self.run_backup(attribution=True)
            self.assertEqual(result["sent"], 3, (result, await db.get_all_sys_logs()))
            self.assertEqual([s["reply_to_message_id"] for s in self.sent], [80, 80])
            self.assertIn("Name", self.sent[0]["captions"][0])
            self.assertIn("Name", self.sent[1]["caption"])
            await self.run_backup()
            self.assertEqual(len(self.sent), 2)

    async def test_missing_target_group_fails_before_post(self):
        self.channels[TARGET].linked_chat = None
        result = await self.run_backup()
        self.assertEqual(result["status"], "failed")
        self.assertIn("讨论群", result["error"])
        self.assertFalse(self.sent)

    async def test_never_send_to_wrong_discussion_or_plain_group(self):
        self.roots[22].peer_id = raw.types.PeerChannel(channel_id=33)
        result = await self.run_backup()
        self.assertEqual(result["status"], "partial_failed")
        self.assertEqual(result["comments"]["failed_batches"], 1)
        self.assertEqual(len(self.sent), 1)
        self.roots[22].peer_id = raw.types.PeerChannel(channel_id=44)
        self.items = [reply(51, 49, 49)]
        result = await self.run_backup()
        self.assertEqual(result["comments"]["failed_batches"], 1)
        self.assertEqual(len(self.sent), 1)

    async def test_unconfirmed_comment_is_not_repeated_or_checkpointed(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        self.items = [reply(51)]
        self.app.copy_message.side_effect = [Obj(id=None)]
        for _ in range(2):
            result = await self.run_backup()
            self.assertEqual(result["comments"]["unmapped"], 1, result)
        self.assertEqual(self.app.copy_message.await_count, 1)
        self.assertEqual(await db.get_comment_checkpoint(SRC_GROUP, 50, DST_GROUP, 80), 0)

    async def test_failure_does_not_advance_checkpoint_or_block_retry(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        self.app.copy_message.side_effect = [BadRequest("DENIED")]
        result = await self.run_backup()
        self.assertEqual(result["comments"]["failed"], 2)
        self.assertEqual(self.app.copy_message.await_count, 1)
        self.assertEqual(await db.get_comment_checkpoint(SRC_GROUP, 50, DST_GROUP, 80), 0)
        self.app.copy_message.side_effect = self.send
        result = await self.run_backup()
        self.assertEqual(result["comments"]["sent"], 2)
        self.assertEqual(self.sent[-1]["reply_to_message_id"], 101)
        self.assertEqual(await db.get_comment_checkpoint(SRC_GROUP, 50, DST_GROUP, 80), 52)

    async def test_no_comments_no_extra_reads_and_disabled_mode_unchanged(self):
        await process.process_master_sync("api", "user", str(SOURCE), str(TARGET), .5, 1, 2, "")
        self.app.get_chat.assert_not_awaited()
        self.posts[0].raw.replies = None
        result = await self.run_backup()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.discussions, [])

    async def test_stop_resume_preserves_first_delivery_and_parent(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        def stop(**kwargs):
            process.sync_state["stop_requested"] = True
            return self.send(**kwargs)
        self.app.copy_message.side_effect = stop
        result = await self.run_backup()
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["comments"]["sent"], 1)
        self.app.copy_message.side_effect = self.send
        result = await self.run_backup()
        self.assertEqual(result["comments"]["sent"], 1)
        self.assertEqual([m["message_id"] for m in self.sent], [51, 52])
        self.assertEqual(self.sent[-1]["reply_to_message_id"], 101)

    async def test_same_group_or_protected_source_fails_closed(self):
        self.channels[TARGET].linked_chat.id = SRC_GROUP
        self.assertEqual((await self.run_backup())["status"], "failed")
        self.channels[TARGET].linked_chat.id = DST_GROUP
        self.channels[SOURCE].linked_chat.has_protected_content = True
        self.assertEqual((await self.run_backup())["status"], "failed")
        self.assertFalse(self.sent)

    async def test_missing_parent_and_flat_mode_stay_inside_thread(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        self.items = [reply(55, 54), reply(56, 55)]
        await self.run_backup(replies=False)
        self.items.append(reply(57, 53))
        await self.run_backup()
        self.assertEqual([s["reply_to_message_id"] for s in self.sent], [80, 80, 80])

    async def test_new_target_root_has_independent_progress(self):
        await db.save_msg_mapping(SOURCE, 1, TARGET, 101)
        self.assertEqual((await self.run_backup())["sent"], 2)
        self.roots[22].id = 1000
        self.assertEqual((await self.run_backup())["sent"], 2)
        self.assertEqual([s["reply_to_message_id"] for s in self.sent], [80, 101, 1000, 103])

    async def test_start_options_and_incompatible_modes(self):
        params = dict(mode="api", target_type="channel", source_id=str(SOURCE), target_id=str(TARGET),
                      sender="user", delay=.5, start_id=1, end_id=2, json_path="", json_source_username="",
                      force_send="0", hash_perturb="0", clone_fallback_to_user="1", sync_comments=True)
        for change in ({"comment_only": True, "sync_comments": False}, {"mode": "clone"},
                       {"target_type": "saved"}, {"source_type": "private"}, {"force_send": "1"}):
            bg = BackgroundTasks()
            result = await route.start_sync(bg, **(params | change))
            self.assertEqual(result["status"], "error")
            self.assertEqual(bg.tasks, [])
        worker = AsyncMock()
        with patch.object(route.runtime, "_get_loaded_or_patched_bot_engine", return_value=process.bot_engine), \
             patch.object(route.runtime, "_ensure_process_master_sync_loaded", AsyncMock(return_value=worker)):
            bg = BackgroundTasks()
            result = await route.start_sync(bg, **params, comment_media=False, comment_attribution=True)
            self.assertEqual(result["status"], "success", result)
            await bg()
            self.assertEqual(worker.await_args.kwargs["comment_options"], dict(media=False, attribution=True, replies=True))
            bg = BackgroundTasks()
            result = await route.start_sync(bg, **params, comment_only=True)
            self.assertEqual(result["status"], "success", result)
            await bg()
            self.assertTrue(worker.await_args.kwargs["comment_options"]["only"])
