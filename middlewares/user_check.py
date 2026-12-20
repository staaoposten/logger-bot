import logging
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware, Bot
from aiogram.types import TelegramObject, User

from middlewares.whitelist import _parse_ids
from repo import Repo
from repo.modules.users import UserData
from utils.config import config
from utils.encryptor import get_text_hash

_allowed = _parse_ids(config.BOT.allowed_ids or "")


async def _restore_connection(repo: Repo, bot: Bot, business_connection_id: str) -> None:
    """
    Registers the owner of a business connection the bot has no record of.

    Telegram sends the business_connection update only once, so if the bot was offline
    (or crashing) at that moment, the user is never saved and every business message
    is silently dropped. Fetching the connection on demand recovers from that.
    """
    connection_id = get_text_hash(business_connection_id)
    if repo.users.get_by_connection(connection_id) is not None:
        return

    try:
        bc = await bot.get_business_connection(business_connection_id=business_connection_id)
    except Exception as e:
        logging.error(f"Could not fetch business connection: {e}")
        return

    if not bc.is_enabled:
        return
    if _allowed and bc.user.id not in _allowed:
        logging.warning(f"Business connection owner {bc.user.id} is not in ALLOWED_IDS")
        return

    user_data = repo.users.get(bc.user.id)
    if user_data is None:
        repo.users.add(UserData(id=bc.user.id, connection_id=connection_id, language=bc.user.language_code))
    else:
        user_data.connection_id = connection_id
        repo.users.update(user_data)

    logging.info(f"Restored missed business connection for user {bc.user.id}")


class UsersMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]], event: TelegramObject,
                       data: Dict[str, Any]) -> Any:
        repo: Repo = data["repo"]
        user: User = data.get("event_from_user", None)

        business_connection_id = getattr(data.get("event_context"), "business_connection_id", None)
        if business_connection_id is not None:
            await _restore_connection(repo, data["bot"], business_connection_id)

        if user is None:
            return await handler(event, data)

        user_data = repo.users.get(user.id)

        if user_data is None or data.get('business_connection_id') is None:
            return await handler(event, data)

        connection_id = get_text_hash(data['business_connection_id'])
        if user_data.connection_id != connection_id:
            user_data.connection_id = connection_id
            repo.save()

        return await handler(event, data)
