import json

from aiogram import Bot
from aiogram.enums import ContentType
from aiogram.types import Message


CAPTION_MEDIA = (
    ContentType.PHOTO, ContentType.VIDEO, ContentType.ANIMATION,
    ContentType.VOICE, ContentType.AUDIO, ContentType.DOCUMENT, ContentType.LIVE_PHOTO,
)


def file_id(message: Message) -> str:
    if message.live_photo:
        photo = message.photo or message.live_photo.photo
        return json.dumps([message.live_photo.file_id, photo[-1].file_id if photo else None])
    if message.photo:
        return message.photo[-1].file_id
    return getattr(message, message.content_type.value).file_id


async def send_media(bot: Bot, chat_id: int, media_type: str, media: str, caption: str | None) -> None:
    if media_type == ContentType.LIVE_PHOTO:
        video, photo = json.loads(media)
        if photo:
            await bot.send_live_photo(chat_id=chat_id, live_photo=video, photo=photo, caption=caption)
        else:
            await bot.send_video(chat_id=chat_id, video=video, caption=caption)
        return
    senders = {
        ContentType.PHOTO: bot.send_photo,
        ContentType.VIDEO: bot.send_video,
        ContentType.ANIMATION: bot.send_animation,
        ContentType.VOICE: bot.send_voice,
        ContentType.AUDIO: bot.send_audio,
        ContentType.DOCUMENT: bot.send_document,
    }
    await senders[media_type](chat_id=chat_id, caption=caption, **{media_type: media})
