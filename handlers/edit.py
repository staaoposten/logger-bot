import html
import logging

from aiogram import Router, Bot
from aiogram.enums import ContentType
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.media_group import MediaGroupBuilder

from filters.ContentTypeFilter import ContentTypeFilter
from handlers.media import CAPTION_MEDIA, file_id, send_media
from repo import Repo
from utils.encryptor import get_text_hash, TextEncryptor

message_edit_route = Router()


@message_edit_route.edited_business_message(ContentTypeFilter(ContentType.TEXT, *CAPTION_MEDIA))
async def message_edited(bm: Message, bot: Bot, repo: Repo) -> None:
    connection_id = get_text_hash(bm.business_connection_id)
    user = repo.users.get_by_connection(connection_id)
    if user is None or bm.from_user is None or user.id == bm.from_user.id:
        return

    message = repo.messages.get(message_id=bm.message_id, connection_id=connection_id, chat_id=bm.chat.id)
    if message is None:
        return

    cipher = TextEncryptor(key=bm.business_connection_id)
    chat = bm.chat
    user_link = f"https://t.me/{chat.username}" if chat.username else f"tg://user?id={chat.id}"
    text = _("<b>✏ Editing noticed!</b>"
             "\n\nOld message by <b><a href='{user_link}'>{name}</a></b>:"
             "<blockquote expandable>{old_msg}</blockquote>"
             "\nNew message:"
             "<blockquote expandable>{new_msg}</blockquote>",
             locale=user.language).format(user_link=user_link,
                                          name=html.escape(chat.full_name or str(chat.id)),
                                          new_msg=bm.html_text,
                                          old_msg=cipher.decrypt(message.message) if message.message else "")

    message.message = cipher.encrypt(bm.html_text) if bm.html_text else None
    if bm.content_type == ContentType.TEXT:
        repo.messages.update(message)
        await bot.send_message(chat_id=user.id, text=text)
        return

    old_type = message.media_type
    old_media = cipher.decrypt(message.media)
    media = file_id(bm)
    media_type = bm.content_type.value
    message.media = cipher.encrypt(media)
    message.media_type = media_type
    repo.messages.update(message)

    if old_media == media and old_type == media_type:
        await send_media(bot, user.id, media_type, media, text)
    elif ({old_type, media_type} <= {ContentType.PHOTO, ContentType.VIDEO}
          or old_type == media_type in (ContentType.AUDIO, ContentType.DOCUMENT)):
        group = MediaGroupBuilder(caption=text)
        group.add(type=old_type, media=old_media)
        group.add(type=media_type, media=media)
        await bot.send_media_group(chat_id=user.id, media=group.build())
    else:
        await send_media(bot, user.id, old_type, old_media, text)
        await send_media(bot, user.id, media_type, media, None)


@message_edit_route.edited_business_message()
async def not_handled(msg: Message):
    logging.warning("Edit of type %s is not handled", msg.content_type)
