import html
import json
from time import time

from aiogram import Bot, Router
from aiogram.enums import ContentType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from cryptography.fernet import InvalidToken

from filters.ContentTypeFilter import ContentTypeFilter
from handlers.content import EDITABLE, snapshot
from handlers.formatting import author, preview, quote
from repo import Repo
from repo.modules.messages import MessageData
from utils.encryptor import get_text_hash, TextEncryptor

message_receive_route = Router()


def label_cipher(bot):
    return TextEncryptor(get_text_hash(f"chat-label:{bot.token}")[:32])


def chat_label(bot, chat):
    if chat.label:
        try:
            return label_cipher(bot).decrypt(chat.label)
        except InvalidToken:
            pass
    return str(chat.chat_id)


async def profile_changes(bot, msg, chat, cipher, language):
    previous = json.loads(cipher.decrypt(chat.profile)) if chat.profile else {}
    current = {"name": msg.from_user.full_name, "username": msg.from_user.username}
    try:
        photos = await bot.get_user_profile_photos(user_id=msg.from_user.id, limit=1)
        current["photo"] = photos.photos[0][-1].file_unique_id if photos.photos else None
    except TelegramAPIError:
        if "photo" in previous:
            current["photo"] = previous["photo"]

    lines = []
    for key, label in (("name", _("Name", locale=language)), ("username", _("Username", locale=language))):
        if key in previous and previous[key] != current[key]:
            old, new = (html.escape(value or "—") for value in (previous[key], current[key]))
            lines.append(f"{label}  {old} → {new}")
    if "photo" in previous and current.get("photo") != previous["photo"]:
        lines.append(_("Profile photo changed", locale=language))
    chat.profile = cipher.encrypt(json.dumps(current))
    return lines


@message_receive_route.business_message(
    ContentTypeFilter(ContentType.STICKER, ContentType.VIDEO_NOTE, *EDITABLE)
)
async def receive_message(msg: Message, repo: Repo, bot: Bot) -> None:
    cid = get_text_hash(msg.business_connection_id)
    user = repo.users.get_by_connection(cid)
    if user is None or msg.from_user is None or user.id == msg.from_user.id or not msg.message_id:
        return

    active = repo.settings.active(cid, msg.chat.id)
    if not active:
        return
    prefs, chat = active
    cipher = TextEncryptor(key=msg.business_connection_id)
    message = MessageData(connection_id=cid, chat_id=msg.chat.id, message_id=msg.message_id,
                          sent_at=int(msg.date.timestamp()))
    if prefs.context and msg.reply_to_message and msg.reply_to_message.chat.id == msg.chat.id:
        message.reply_id = msg.reply_to_message.message_id
    text = snapshot(msg, message, cipher)
    if not repo.messages.add(message):
        return

    if prefs.retention and chat.last_seen <= time() - prefs.retention * 86400:
        chat.profile = None
    chat.last_seen = int(time())
    chat.label = label_cipher(bot).encrypt(msg.chat.full_name or str(chat.chat_id))
    repo.settings.save(chat)
    notices = []
    if chat.profiles:
        lines = await profile_changes(bot, msg, chat, cipher, user.language)
        if not repo.messages.get(msg.message_id, cid, msg.chat.id):
            return
        active = repo.settings.active(cid, msg.chat.id)
        if not active:
            return
        latest = active[1]
        if latest.profiles and latest.last_seen == chat.last_seen:
            latest.profile = chat.profile
            repo.settings.save(latest)
            if lines:
                notices.append(_("Profile changed", locale=user.language) + "\n" + "\n".join(lines))
        chat = latest
    if chat.incoming:
        body = preview(text, 500) if text else msg.content_type.value
        notices.append(_("New message", locale=user.language) + quote(body))
    if notices:
        await bot.send_message(chat_id=user.id, text=author(msg.chat, msg.from_user) + "\n" + "\n".join(notices))
