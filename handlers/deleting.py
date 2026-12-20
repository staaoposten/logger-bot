import asyncio
import logging

from aiogram import Router, Bot
from aiogram.enums import ContentType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BusinessMessagesDeleted
from aiogram.utils.i18n import gettext as _
from cryptography.fernet import InvalidToken

from handlers.content import replay_rich, saved_text
from handlers.formatting import author, context, deliver_text, expired, quote
from handlers.media import send_media
from repo import Repo
from repo.modules.messages import MessageData
from repo.modules.users import UserData
from utils.encryptor import get_text_hash, TextEncryptor

message_delete_route = Router()


async def send_deleted(bot: Bot, user: UserData, message: MessageData, cipher: TextEncryptor, header: str) -> None:
    if message.rich_content:
        try:
            rich = replay_rich(cipher.decrypt(message.rich_content))
            await bot.send_message(chat_id=user.id, text=header)
            await bot.send_rich_message(chat_id=user.id, rich_message=rich)
            return
        except (ValueError, TelegramBadRequest, InvalidToken):
            logging.warning("Using the text preview for a rich message")
    text = header
    if message.message:
        text += "\n" + quote(saved_text(message, cipher))
    if message.is_media and len(text) > 1024:
        await deliver_text(bot, user.id, text)
        text = None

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
            notice = await bot.send_message(chat_id=user.id, text=text or header)
            await bot.send_message(
                chat_id=user.id, reply_to_message_id=notice.message_id,
                text=_("<b>Voice message can't be sent because of your privacy settings!</b>", locale=user.language)
            )
    else:
        await deliver_text(bot, user.id, text)


@message_delete_route.deleted_business_messages()
async def messages_deleted(bdm: BusinessMessagesDeleted, bot: Bot, repo: Repo) -> None:
    connection_id = get_text_hash(bdm.business_connection_id)
    user = repo.users.get_by_connection(connection_id)
    if user is None:
        return

    chat = bdm.chat
    header = "<b>" + _("Message deleted", locale=user.language) + "</b> · " + author(chat)
    cipher = TextEncryptor(key=bdm.business_connection_id)
    for message_id in bdm.message_ids:
        message = repo.messages.for_event(message_id, connection_id, chat.id, private=chat.type == "private")
        if message is None:
            continue
        active = repo.settings.active(connection_id, chat.id)
        if not active:
            return
        prefs, settings = active
        if expired(message, prefs) or (message.chat_id is None and settings.legacy_cleared):
            continue
        if settings.deletions:
            try:
                details = context(repo, message, prefs, cipher, user.language)
                await send_deleted(bot, user, message, cipher, header + details)
            except (TelegramBadRequest, InvalidToken):
                logging.warning("Could not send deletion notification for message %s", message_id)
                continue
        message.chat_id = chat.id
        repo.messages.delete(message)
        if settings.deletions:
            await asyncio.sleep(0.4)
