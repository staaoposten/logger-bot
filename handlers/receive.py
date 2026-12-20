import logging

from aiogram import Router
from aiogram.enums import ContentType
from aiogram.types import Message

from filters.ContentTypeFilter import ContentTypeFilter
from handlers.media import CAPTION_MEDIA, file_id
from repo import Repo
from repo.modules.messages import MessageData
from utils.encryptor import get_text_hash, TextEncryptor

message_receive_route = Router()


@message_receive_route.business_message(
    ContentTypeFilter(ContentType.TEXT, ContentType.STICKER, ContentType.VIDEO_NOTE, *CAPTION_MEDIA)
)
async def receive_message(msg: Message, repo: Repo) -> None:
    connection_id = get_text_hash(msg.business_connection_id)
    user = repo.users.get_by_connection(connection_id)
    if user is None or msg.from_user is None or user.id == msg.from_user.id:
        return

    cipher = TextEncryptor(key=msg.business_connection_id)
    message = MessageData(connection_id=connection_id, chat_id=msg.chat.id, message_id=msg.message_id)
    if msg.text is not None or msg.caption is not None:
        message.message = cipher.encrypt(msg.html_text)

    if msg.content_type == ContentType.STICKER:
        message.is_sticker = True
        message.sticker = cipher.encrypt(msg.sticker.file_id)
    elif msg.content_type != ContentType.TEXT:
        message.is_media = True
        message.media_type = msg.content_type.value
        message.media = cipher.encrypt(file_id(msg))

    repo.messages.add(message)


@message_receive_route.business_message()
async def not_handled(msg: Message):
    logging.warning("Message of type %s is not handled", msg.content_type)
