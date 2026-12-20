from aiogram import Router, Bot
from aiogram.enums import ContentType
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from aiogram.utils.media_group import MediaGroupBuilder

from filters.ContentTypeFilter import ContentTypeFilter
from handlers.content import EDITABLE, saved_text, snapshot
from handlers.formatting import author, context, deliver_text, expired, quote, versions
from handlers.media import send_media
from repo import Repo
from utils.encryptor import get_text_hash, TextEncryptor

message_edit_route = Router()


@message_edit_route.edited_business_message(ContentTypeFilter(*EDITABLE))
async def message_edited(bm: Message, bot: Bot, repo: Repo) -> None:
    cid = get_text_hash(bm.business_connection_id)
    user = repo.users.get_by_connection(cid)
    if user is None or bm.from_user is None or user.id == bm.from_user.id:
        return
    message = repo.messages.for_event(bm.message_id, cid, bm.chat.id, private=bm.chat.type == "private")
    if message is None:
        return
    active = repo.settings.active(cid, bm.chat.id)
    if not active:
        return
    prefs, chat = active
    if expired(message, prefs) or (message.chat_id is None and chat.legacy_cleared):
        return

    cipher = TextEncryptor(key=bm.business_connection_id)
    old = saved_text(message, cipher)
    old_type = message.media_type
    old_media = cipher.decrypt(message.media) if message.media else None
    new = snapshot(bm, message, cipher)
    message.chat_id = bm.chat.id
    message.sent_at = message.sent_at or int(bm.date.timestamp())
    repo.messages.update(message)
    if not chat.edits:
        return

    before, after = versions(old, new, prefs.highlight)
    text = "<b>" + _("Message edited", locale=user.language) + "</b> · " + author(bm.chat, bm.from_user)
    text += context(repo, message, prefs, cipher, user.language)
    if before or after:
        text += "\n" + _("Before", locale=user.language) + quote(before or "—")
        text += "\n" + _("After", locale=user.language) + quote(after or "—")

    if not message.is_media:
        await deliver_text(bot, user.id, text)
        return
    if len(text) > 1024:
        await deliver_text(bot, user.id, text)
        text = None

    media = cipher.decrypt(message.media)
    media_type = message.media_type
    if not old_media or (old_media == media and old_type == media_type):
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
