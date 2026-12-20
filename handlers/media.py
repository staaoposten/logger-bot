from aiogram import Bot
from aiogram.enums import ContentType
from aiogram.types import Message


CAPTION_MEDIA = (
    ContentType.PHOTO, ContentType.VIDEO, ContentType.ANIMATION,
    ContentType.VOICE, ContentType.AUDIO, ContentType.DOCUMENT,
)


def file_id(message: Message) -> str:
    if message.photo:
        return message.photo[-1].file_id
    return getattr(message, message.content_type.value).file_id


async def send_media(bot: Bot, chat_id: int, media_type: str, media: str, caption: str | None) -> None:
    senders = {
        ContentType.PHOTO: bot.send_photo,
        ContentType.VIDEO: bot.send_video,
        ContentType.ANIMATION: bot.send_animation,
        ContentType.VOICE: bot.send_voice,
        ContentType.AUDIO: bot.send_audio,
        ContentType.DOCUMENT: bot.send_document,
    }
    await senders[media_type](chat_id=chat_id, caption=caption, **{media_type: media})
