from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto
from aiogram.types import Update
from aiogram.utils.i18n import I18n, SimpleI18nMiddleware
from sqlalchemy import create_engine, inspect, select

from handlers.deleting import message_delete_route
from handlers.edit import message_edit_route
from handlers.formatting import versions
from handlers.menu import menu_route
from handlers.receive import message_receive_route
from repo import Repo
from repo.modules.messages import MessageData
from repo.modules.users import UserData
from utils.encryptor import TextEncryptor, get_text_hash

CONNECTION = "test-connection"
CID = get_text_hash(CONNECTION)
PHOTO = [{"file_id": "p", "file_unique_id": "p", "width": 10, "height": 20}]
AUDIO = {"file_id": "a", "file_unique_id": "a", "duration": 10}


class MessagesTest(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.dp = Dispatcher()
        cls.dp.update.middleware(SimpleI18nMiddleware(i18n=I18n(path="tests")))
        cls.dp.include_routers(menu_route, message_receive_route, message_edit_route, message_delete_route)

    def setUp(self):
        self.bot = AsyncMock(spec=Bot)
        self.bot.id = 99
        self.bot.token = "test-token"
        self.bot.send_message.return_value.message_id = 100
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        self.repo = self.open_repo()
        self.repo.users.add(UserData(id=1, connection_id=CID))
        self.enterContext(patch("handlers.deleting.asyncio.sleep", new_callable=AsyncMock))

    def open_repo(self):
        with patch("repo.repo.create_engine", return_value=self.engine):
            return Repo("test", "", "", 0, "")

    async def dispatch(self, event, chat_id=2, username=None, **fields):
        data = dict(business_connection_id=CONNECTION,
                    chat=dict(id=chat_id, type="private", first_name="<Alex>", username=username), **fields)
        if event != "deleted_business_messages":
            data.setdefault("date", 123456)
            data.setdefault("from_user", dict(id=chat_id, is_bot=False, first_name="Alex"))
        update = Update(update_id=1, **{event: data})
        await self.dp.feed_update(self.bot, update, repo=self.repo)

    async def test_mixed_deletions_skip_missing_and_preserve_other_chats(self):
        await self.dispatch("business_message", message_id=1, text="Hello")
        await self.dispatch("business_message", message_id=1, chat_id=3, text="Private")
        await self.dispatch("business_message", message_id=2, audio=AUDIO, caption="a < b")
        await self.dispatch("business_message", message_id=3, sticker=dict(
            file_id="s", file_unique_id="s", type="regular", width=10, height=10,
            is_animated=False, is_video=False))
        await self.dispatch("deleted_business_messages", message_ids=[0, 1, 42, 2, 3])
        self.assertIn("Hello", self.bot.send_message.await_args_list[0].kwargs["text"])
        self.assertEqual(self.bot.send_audio.await_args.kwargs["audio"], "a")
        self.assertIn("a &lt; b", self.bot.send_audio.await_args.kwargs["caption"])
        self.bot.send_sticker.assert_awaited_once_with(chat_id=1, sticker="s", reply_to_message_id=100)
        self.assertIsNotNone(self.repo.messages.get(1, CID, 3))
        for message_id in (1, 2, 3):
            self.assertIsNone(self.repo.messages.get(message_id, CID, 2))

    async def test_successive_edits_and_deletion_use_latest_version(self):
        await self.dispatch("business_message", message_id=1, text="original")
        await self.dispatch("edited_business_message", message_id=1, text="revised")
        await self.dispatch("business_message", message_id=1, text="original")
        await self.dispatch("edited_business_message", message_id=1, text="final")
        edit = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("revised", edit)
        self.assertIn("&lt;Alex&gt;", edit)
        await self.dispatch("deleted_business_messages", message_ids=[1])
        self.assertIn("final", self.bot.send_message.await_args.kwargs["text"])

    async def test_owner_and_unknown_connections_are_ignored(self):
        await self.dispatch("business_message", message_id=1, chat_id=1, text="from owner")
        self.assertIsNone(self.repo.messages.get(1, CID, 1))
        self.repo.users.disconnect(1, CID)
        await self.dispatch("business_message", message_id=2, text="unregistered")
        self.assertIsNone(self.repo.messages.get(2, CID, 2))
        self.bot.send_message.assert_not_awaited()

    async def test_caption_only_edit_and_media_replacement(self):
        await self.dispatch("business_message", message_id=1, photo=PHOTO, caption="<test>")
        await self.dispatch("edited_business_message", message_id=1, photo=PHOTO)
        self.bot.send_media_group.assert_not_awaited()
        self.assertIn("&lt;test&gt;", self.bot.send_photo.await_args.kwargs["caption"])
        video = dict(file_id="v", file_unique_id="v", duration=1, width=10, height=20)
        await self.dispatch("edited_business_message", message_id=1, video=video, caption="new")
        group = self.bot.send_media_group.await_args.kwargs["media"]
        self.assertEqual([item.media for item in group], ["p", "v"])
        await self.dispatch("deleted_business_messages", message_ids=[1])
        self.assertEqual(self.bot.send_video.await_args.kwargs["video"], "v")
        self.assertIn("new", self.bot.send_video.await_args.kwargs["caption"])

    async def test_failed_delivery_does_not_drop_the_batch(self):
        await self.dispatch("business_message", message_id=1, photo=PHOTO)
        await self.dispatch("business_message", message_id=2, text="ok")
        self.bot.send_photo.side_effect = TelegramBadRequest(
            method=SendPhoto(chat_id=1, photo="p"), message="bad file")
        with self.assertLogs(level="WARNING"):
            await self.dispatch("deleted_business_messages", message_ids=[1, 2])
        self.assertIsNotNone(self.repo.messages.get(1, CID, 2))
        self.assertIsNone(self.repo.messages.get(2, CID, 2))
        self.bot.send_message.assert_awaited_once()

    async def test_reconnect_and_stale_disconnect(self):
        await self.dispatch("business_message", message_id=1, text="old")
        new_id = get_text_hash("new")
        self.repo.messages.add(MessageData(connection_id=new_id, chat_id=2, message_id=1))
        self.repo.users.add(UserData(id=1, connection_id=new_id))
        self.assertIsNone(self.repo.messages.get(1, CID, 2))
        self.assertFalse(self.repo.users.disconnect(1, CID))
        self.assertEqual(self.repo.users.get(1).connection_id, new_id)
        self.assertIsNotNone(self.repo.messages.get(1, new_id, 2))
        self.assertTrue(self.repo.users.disconnect(1, new_id))
        self.assertIsNone(self.repo.users.get(1))
        self.assertIsNone(self.repo.messages.get(1, new_id, 2))

    def test_existing_database_upgrade(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE messages")
            conn.exec_driver_sql("CREATE TABLE messages (id INTEGER PRIMARY KEY, connection_id TEXT, "
                                 "message_id BIGINT, message TEXT, is_sticker BOOLEAN, is_media BOOLEAN, "
                                 "sticker TEXT, media TEXT, media_type TEXT)")
            conn.exec_driver_sql("INSERT INTO messages (connection_id, message_id) VALUES (?, 1)", (CID,))
        self.open_repo()
        repo = self.open_repo()
        self.assertIsNone(repo.messages.get(1, CID, 2))
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(select(MessageData.id)), 1)
        self.assertTrue(inspect(self.engine).get_indexes("messages")[0]["unique"])

    async def command(self, text, owner=1):
        message = dict(message_id=3, chat=dict(id=owner, type="private"), date=123456, text=text,
                       from_user=dict(id=owner, first_name="Owner", is_bot=False))
        await self.dp.feed_update(self.bot, Update(update_id=2, message=message), repo=self.repo)

    async def click(self, route, owner=1, cid=CID):
        data = {"id": "test", "from_user": dict(id=owner, is_bot=False, first_name="Owner"),
                "message": dict(message_id=4, chat=dict(id=owner, type="private"), date=123456, text="menu"),
                "chat_instance": "123", "data": f"m:{cid[:12]}:{route}"}
        await self.dp.feed_update(self.bot, Update(update_id=3, callback_query=data), repo=self.repo)

    async def test_private_menu_and_chat_muting(self):
        await self.command("/menu")
        menu = self.bot.send_message.await_args.kwargs
        self.assertIn("Logger", menu["text"])
        self.assertEqual(menu["reply_markup"].inline_keyboard[0][0].callback_data, f"m:{CID[:12]}:chats")
        await self.dispatch("business_message", message_id=1, text="one")
        await self.click("chats")
        chats = self.bot.edit_message_text.await_args.kwargs["reply_markup"]
        self.assertEqual(chats.inline_keyboard[0][0].text, "<Alex>")
        await self.click("change:2:edits")
        self.assertFalse(self.open_repo().settings.chat(CID, 2).edits)
        self.bot.reset_mock()
        await self.dispatch("edited_business_message", message_id=1, text="two")
        self.bot.send_message.assert_not_awaited()
        await self.dispatch("deleted_business_messages", message_ids=[1])
        self.assertIn("two", self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.repo.settings.totals(CID), (1, 1, 1, 0))

    async def test_stats_survive_muted_deletions_and_ignore_duplicates(self):
        await self.dispatch("business_message", message_id=1, audio=AUDIO)
        await self.dispatch("business_message", message_id=1, audio=AUDIO)
        await self.dispatch("business_message", message_id=2, chat_id=3, text="hello")
        await self.click("change:2:deletions")
        await self.dispatch("deleted_business_messages", message_ids=[1, 1])
        self.bot.send_message.assert_not_awaited()
        self.bot.send_audio.assert_not_awaited()
        self.assertIsNone(self.repo.messages.get(1, CID, 2))
        self.assertEqual(self.repo.settings.totals(CID, 1, 2), (1, 0, 1, 1))
        self.assertEqual(self.repo.settings.totals(CID, 7), (2, 0, 1, 1))
        await self.command("/stats")
        self.assertIn("Received  <b>2</b>", self.bot.send_message.await_args.kwargs["text"])

    async def test_privacy_controls_and_old_buttons(self):
        await self.command("/chat 2")
        await self.click("exclude:2")
        self.assertFalse(self.repo.settings.chat(CID, 2).excluded)
        await self.click("block:2")
        await self.dispatch("business_message", message_id=1, text="excluded")
        self.assertEqual(self.repo.settings.storage(CID), 0)
        await self.click("include:2")
        await self.command("/pause")
        await self.dispatch("business_message", message_id=2, text="paused")
        self.assertEqual(self.repo.settings.storage(CID), 0)
        await self.command("/resume")
        await self.dispatch("business_message", message_id=3, text="stored")
        await self.command("/clear")
        self.repo.users.add(UserData(id=4, connection_id=get_text_hash("other")))
        await self.click("erase", owner=4)
        await self.click("erase", cid=get_text_hash("stale"))
        self.assertEqual(self.repo.settings.storage(CID), 1)
        await self.click("erase")
        self.assertEqual(self.repo.settings.storage(CID), 0)
        self.assertIsNone(self.repo.settings.chat(CID, 2).label)
        self.assertEqual(self.repo.settings.totals(CID), (0, 0, 0, 0))

    async def test_retention_and_disconnect(self):
        with patch("repo.modules.messages.time", return_value=1000):
            await self.dispatch("business_message", message_id=1, text="expired")
        await self.dispatch("business_message", message_id=2, text="fresh")
        await self.click("days:1")
        self.assertEqual(self.repo.settings.storage(CID), 2)
        await self.click("save_days:1")
        self.assertIsNone(self.repo.messages.get(1, CID, 2))
        self.assertEqual(self.repo.settings.storage(CID), 1)
        self.assertEqual(self.repo.settings.totals(CID, 1), (1, 0, 0, 0))
        self.repo.users.disconnect(1, CID)
        self.assertEqual(self.repo.settings.totals(CID), (0, 0, 0, 0))
        self.assertIsNone(self.repo.settings.chat(CID, 2))

    async def test_diff_and_reply_context(self):
        await self.dispatch("business_message", message_id=1, text="When <&>")
        reply = dict(message_id=1, date=123456, chat=dict(id=2, type="private"))
        await self.dispatch("business_message", message_id=2, text="At noon", reply_to_message=reply)
        await self.dispatch("edited_business_message", message_id=2, text="At midnight")
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("<s>noon</s>", text)
        self.assertIn("<b>midnight</b>", text)
        self.assertIn("When &lt;&amp;&gt;", text)
        self.assertIn("UTC", text)
        await self.click("toggle:context")
        await self.click("toggle:highlight")
        await self.dispatch("edited_business_message", message_id=2, text="At dawn")
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertNotIn("UTC", text)
        self.assertNotIn("When", text)
        self.assertNotIn("<s>", text)

    async def test_first_letter_edit_with_appended_sentence(self):
        extra = ", the first letter was changed, wasnt it?"
        await self.dispatch("business_message", message_id=1, text="test")
        await self.dispatch("edited_business_message", message_id=1, text="eest" + extra)
        alert = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("<s>t</s>est</blockquote>", alert)
        self.assertIn(f"<b>e</b>est<b>{extra}</b></blockquote>", alert)

    def test_letter_changes_in_words(self):
        cases = [
            ("!test", "?eest", "<s>!</s><s>t</s>est", "<b>?</b><b>e</b>est"),
            ("foo_bar", "foo_baz", "foo_ba<s>r</s>", "foo_ba<b>z</b>"),
            ("cat", "cut", "c<s>a</s>t", "c<b>u</b>t"),
            ("plan", "plane", "plan", "plan<b>e</b>"),
            ("plans", "plan", "plan<s>s</s>", "plan"),
            ("кіт &amp; кит", "кит &amp; кіт", "к<s>і</s>т &amp; к<s>и</s>т", "к<b>и</b>т &amp; к<b>і</b>т"),
        ]
        for old, new, before, after in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(versions(old, new, True), (before, after))
                self.assertEqual(versions(old, new, False), (old, new))

    async def test_profile_and_incoming_alerts(self):
        await self.command("/chat 2")
        await self.click("change:2:profiles")
        self.bot.get_user_profile_photos.return_value.photos = []
        await self.dispatch("business_message", message_id=1, text="first")
        self.assertEqual(self.bot.send_message.await_count, 1)
        await self.click("change:2:incoming")
        await self.dispatch("business_message", message_id=2, text="<hello>",
                            from_user=dict(id=2, is_bot=False, first_name="New", username="nick"))
        alert = self.bot.send_message.await_args.kwargs
        self.assertEqual(alert["chat_id"], 1)
        self.assertIn("Alex → New", alert["text"])
        self.assertIn('href="https://t.me/nick"', alert["text"])
        self.assertIn("&lt;hello&gt;", alert["text"])
        self.assertNotIn("nick", self.repo.settings.chat(CID, 2).profile)
        await self.click("change:2:profiles")
        self.assertIsNone(self.repo.settings.chat(CID, 2).profile)

    async def test_rich_edit_and_replay(self):
        blocks = [{"type": "paragraph", "text": ["A ", {"type": "bold", "text": "secret"}]},
                  {"type": "photo", "photo": PHOTO}]
        await self.dispatch("business_message", message_id=1, rich_message=dict(blocks=blocks))
        self.assertNotIn("secret", self.repo.messages.get(1, CID, 2).rich_content)
        blocks[0]["text"] = "Changed"
        await self.dispatch("edited_business_message", message_id=1, rich_message=dict(blocks=blocks))
        self.assertIn("secret", self.bot.send_message.await_args.kwargs["text"])
        await self.dispatch("deleted_business_messages", message_ids=[1])
        rich = self.bot.send_rich_message.await_args.kwargs["rich_message"]
        self.assertEqual(rich.blocks[0].text, "Changed")
        self.assertEqual(rich.blocks[1].photo.media, "p")

    async def test_live_photo_and_checklist(self):
        live = dict(file_id="live", file_unique_id="lp", width=5, height=5, duration=2, photo=PHOTO)
        await self.dispatch("business_message", message_id=1, live_photo=live)
        checklist = dict(title="Shopping", tasks=[dict(id=1, text="Milk")])
        await self.dispatch("business_message", message_id=2, checklist=checklist)
        await self.dispatch("deleted_business_messages", message_ids=[1, 2])
        self.assertEqual(self.bot.send_live_photo.await_args.kwargs["photo"], "p")
        self.assertIn("Milk", self.bot.send_message.await_args.kwargs["text"])

    def test_existing_scoped_chats_are_migrated_once(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE chat_settings")
            conn.exec_driver_sql("DROP TABLE messages")
            conn.exec_driver_sql("CREATE TABLE messages (id INTEGER PRIMARY KEY, connection_id TEXT, "
                                 "chat_id BIGINT, message_id BIGINT, message TEXT, is_sticker BOOLEAN, "
                                 "is_media BOOLEAN, sticker TEXT, media TEXT, media_type TEXT)")
            conn.exec_driver_sql("INSERT INTO messages (connection_id, chat_id, message_id) "
                                 "VALUES (?, 2, 1), (?, 2, 2), (?, NULL, 3)", (CID, CID, CID))
        self.open_repo()
        repo = self.open_repo()
        chats = repo.settings.chats(CID, 0, 10)
        self.assertEqual([chat.chat_id for chat in chats], [2])
        self.assertTrue(chats[0].edits and chats[0].deletions)
        self.assertFalse(chats[0].incoming or chats[0].profiles)
        self.assertIsNotNone(repo.messages.get(1, CID, 2).stored_at)
        self.assertEqual(repo.settings.storage(CID), 3)

    async def test_poll_and_long_message_delivery(self):
        poll = dict(id="1", question="Choose <one>", total_voter_count=0, type="regular", is_closed=False,
                    is_anonymous=True, allows_multiple_answers=False, allows_revoting=False, members_only=False,
                    options=[dict(persistent_id="1", text="Tuesday", voter_count=0),
                             dict(persistent_id="2", text="Wednesday", voter_count=0)])
        await self.dispatch("business_message", message_id=1, poll=poll)
        await self.dispatch("deleted_business_messages", message_ids=[1])
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("Tuesday", text)
        self.assertIn("&lt;one&gt;", text)
        self.bot.reset_mock()
        await self.dispatch("business_message", message_id=2, text="a" * 4096)
        await self.dispatch("edited_business_message", message_id=2, text="b" * 4096)
        chunks = [call.kwargs["text"] for call in self.bot.send_message.await_args_list]
        self.assertIn('href="tg://user?id=2"', chunks[0])
        self.assertTrue(all(len(chunk) <= 4096 for chunk in chunks))
        self.assertIn("a" * 4096, "".join(chunks))
        self.assertIn("b" * 4096, "".join(chunks))

    async def test_exclusion_removes_only_the_selected_chat(self):
        for chat_id in (2, 3):
            await self.dispatch("business_message", chat_id=chat_id, message_id=1, text="saved")
        await self.click("block:2")
        self.assertIsNone(self.repo.messages.get(1, CID, 2))
        self.assertIsNotNone(self.repo.messages.get(1, CID, 3))
        self.assertEqual(self.repo.settings.totals(CID), (1, 0, 0, 0))
        self.assertTrue(self.repo.settings.chat(CID, 2).excluded)
        self.assertIsNone(self.repo.settings.chat(CID, 2).label)

    def seed_legacy(self, message_id, text, cid=CID, photo=False):
        cipher = TextEncryptor(CONNECTION)
        with self.engine.begin() as conn:
            conn.execute(MessageData.__table__.insert().values(
                connection_id=cid, message_id=message_id, message=cipher.encrypt(text),
                is_media=photo, media_type="photo" if photo else None,
                media=cipher.encrypt("old-photo") if photo else None
            ))

    async def test_deletion_after_upgrade_and_restart(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE messages")
            conn.exec_driver_sql("CREATE TABLE messages (id INTEGER PRIMARY KEY, connection_id TEXT, "
                                 "message_id BIGINT, message TEXT, is_sticker BOOLEAN, is_media BOOLEAN, "
                                 "sticker TEXT, media TEXT, media_type TEXT)")
            conn.exec_driver_sql("INSERT INTO messages (connection_id, message_id, message) VALUES (?, 1, ?)",
                                 (CID, TextEncryptor(CONNECTION).encrypt("before upgrade")))
        self.repo = self.open_repo()
        await self.dispatch("business_message", message_id=2, text="before restart")
        self.repo = self.open_repo()
        await self.dispatch("deleted_business_messages", username="Alex_1", message_ids=[1, 2])
        alerts = [call.kwargs["text"] for call in self.bot.send_message.await_args_list]
        self.assertIn("before upgrade", alerts[0])
        self.assertIn("before restart", alerts[1])
        for alert in alerts:
            self.assertIn('<a href="https://t.me/Alex_1">&lt;Alex&gt;</a>', alert)
        self.assertEqual(self.repo.settings.storage(CID), 0)
        self.assertEqual(self.repo.settings.totals(CID, chat_id=2), (1, 0, 2, 0))

    async def test_legacy_edit_scopes_row_and_preserves_latest_version(self):
        self.seed_legacy(1, "original")
        await self.dispatch("edited_business_message", message_id=1, text="changed", username="Alex_1")
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("original", text)
        self.assertIn('href="https://t.me/Alex_1"', text)
        self.repo = self.open_repo()
        self.assertIsNotNone(self.repo.messages.get(1, CID, 2))
        await self.dispatch("deleted_business_messages", chat_id=3, message_ids=[1])
        self.assertEqual(self.bot.send_message.await_count, 1)
        await self.dispatch("deleted_business_messages", message_ids=[1])
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("changed", text)
        self.assertIn('href="tg://user?id=2"', text)

    async def test_legacy_matching_ignores_conflicts_and_other_connections(self):
        self.seed_legacy(1, "duplicate")
        self.seed_legacy(1, "duplicate")
        self.seed_legacy(2, "other account", cid=get_text_hash("other"))
        self.seed_legacy(3, "missing chat")
        await self.dispatch("business_message", chat_id=3, message_id=3, text="scoped")
        self.seed_legacy(4, "private only")
        self.assertIsNone(self.repo.messages.for_event(4, CID, -100, private=False))
        await self.dispatch("deleted_business_messages", message_ids=[1, 2, 3])
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(self.repo.settings.storage(CID), 5)

    async def test_legacy_media_and_cleared_chats(self):
        self.seed_legacy(1, "a < b & c", photo=True)
        await self.dispatch("deleted_business_messages", message_ids=[1], username="Alex_1")
        caption = self.bot.send_photo.await_args.kwargs["caption"]
        self.assertIn("a &lt; b &amp; c", caption)
        self.assertIn('href="https://t.me/Alex_1"', caption)
        self.seed_legacy(2, "cleared")
        await self.click("block:2")
        await self.click("include:2")
        self.repo = self.open_repo()
        await self.dispatch("edited_business_message", message_id=2, text="edit")
        await self.dispatch("deleted_business_messages", message_ids=[2])
        self.bot.send_message.assert_not_awaited()

    def test_existing_chat_preferences_survive_upgrade(self):
        chat = self.repo.settings.chat(CID, 2, create=True)
        chat.excluded = True
        self.repo.settings.save(chat)
        chat = self.repo.settings.chat(CID, 3, create=True)
        chat.deletions = False
        self.repo.settings.save(chat)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE chat_settings DROP COLUMN legacy_cleared")
        self.open_repo()
        repo = self.open_repo()
        self.assertTrue(repo.settings.chat(CID, 2).legacy_cleared)
        self.assertFalse(repo.settings.chat(CID, 3).legacy_cleared)
        self.assertFalse(repo.settings.chat(CID, 3).deletions)
