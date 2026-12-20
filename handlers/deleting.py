import asyncio
import html
import logging

from aiogram import Router, Bot
from aiogram.enums import ContentType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BusinessMessagesDeleted
from aiogram.utils.i18n import gettext as _
from cryptography.fernet import InvalidToken

from handlers.media import send_media
from repo import Repo
from repo.modules.messages import MessageData
from repo.modules.users import UserData
from utils.encryptor import get_text_hash, TextEncryptor

message_delete_route = Router()


async def send_deleted(bot: Bot, user: UserData, message: MessageData, cipher: TextEncryptor, header: str) -> None:
    text = header
    if message.message is not None:
        text += f"<blockquote expandable>{cipher.decrypt(message.message)}</blockquote>"

    if message.is_sticker or message.media_type == ContentType.VIDEO_NOTE:
        notice = await bot.send_message(chat_id=user.id, text=text)
        if message.is_sticker:
            await bot.send_sticker(chat_id=user.id, reply_to_message_id=notice.message_id,
                                   sticker=cipher.decrypt(message.sticker))
        else:
            await bot.send_video_note(chat_id=user.id, reply_to_message_id=notice.message_id,
                                      video_note=cipher.decrypt(message.media))
    elif message.is_media:
        try:
            await send_media(bot, user.id, message.media_type, cipher.decrypt(message.media), text)
        except TelegramBadRequest:
            if message.media_type != ContentType.VOICE:
                raise
            notice = await bot.send_message(chat_id=user.id, text=text)
            await bot.send_message(
                chat_id=user.id, reply_to_message_id=notice.message_id,
                text=_("<b>Voice message can't be sent because of your privacy settings!</b>", locale=user.language)
            )
    else:
        await bot.send_message(chat_id=user.id, text=text)


@message_delete_route.deleted_business_messages()
async def messages_deleted(bdm: BusinessMessagesDeleted, bot: Bot, repo: Repo) -> None:
    connection_id = get_text_hash(bdm.business_connection_id)
    user = repo.users.get_by_connection(connection_id)
    if user is None:
        return

    chat = bdm.chat
    user_link = f"https://t.me/{chat.username}" if chat.username else f"tg://user?id={chat.id}"
    header = _("<b>🗑 Deletion noticed!</b>"
               "\n\nMessage by <b><a href='{user_link}'>{name}</a></b>:",
               locale=user.language).format(user_link=user_link, name=html.escape(chat.full_name or str(chat.id)))
    cipher = TextEncryptor(key=bdm.business_connection_id)
    for message_id in bdm.message_ids:
        message = repo.messages.get(message_id=message_id, connection_id=connection_id, chat_id=chat.id)
        if message is None:
            continue
        try:
            await send_deleted(bot, user, message, cipher, header)
        except (TelegramBadRequest, InvalidToken):
            logging.warning("Could not send deletion notification for message %s", message_id)
            continue
        repo.messages.delete(message)
        await asyncio.sleep(0.4)
