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
from handlers.receive import message_receive_route
from repo import Repo
from repo.modules.messages import MessageData
from repo.modules.users import UserData
from utils.encryptor import get_text_hash

CONNECTION = "test-connection"
CID = get_text_hash(CONNECTION)
PHOTO = [{"file_id": "p", "file_unique_id": "p", "width": 10, "height": 20}]
AUDIO = {"file_id": "a", "file_unique_id": "a", "duration": 10}


class MessagesTest(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.dp = Dispatcher()
        cls.dp.update.middleware(SimpleI18nMiddleware(i18n=I18n(path="tests")))
        cls.dp.include_routers(message_receive_route, message_edit_route, message_delete_route)

    def setUp(self):
        self.bot = AsyncMock(spec=Bot)
        self.bot.id = 99
        self.bot.send_message.return_value.message_id = 100
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        self.repo = self.open_repo()
        self.repo.users.add(UserData(id=1, connection_id=CID))
        self.enterContext(patch("handlers.deleting.asyncio.sleep", new_callable=AsyncMock))

    def open_repo(self):
        with patch("repo.repo.create_engine", return_value=self.engine):
            return Repo("test", "", "", 0, "")

    async def dispatch(self, event, chat_id=2, **fields):
        data = dict(business_connection_id=CONNECTION,
                    chat=dict(id=chat_id, type="private", first_name="<Alex>"), **fields)
        if event != "deleted_business_messages":
            data.update(date=123456, from_user=dict(id=chat_id, is_bot=False, first_name="Alex"))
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
