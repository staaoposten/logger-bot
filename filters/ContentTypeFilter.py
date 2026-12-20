from aiogram.enums import ContentType
from aiogram.filters import Filter
from aiogram.types import Message


class ContentTypeFilter(Filter):
    def __init__(self, *types: ContentType) -> None:
        self.types = types

    async def __call__(self, message: Message) -> bool:
        return message.content_type in self.types
