import logging
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware, Bot
from aiogram.types import Update

from middlewares.whitelist import _parse_ids
from repo import Repo
from repo.modules.users import UserData
from utils.config import config
from utils.encryptor import get_text_hash

_allowed = _parse_ids(config.BOT.allowed_ids or "")


async def _restore_connection(repo: Repo, bot: Bot, business_connection_id: str) -> bool:
    """
    Registers the owner of a business connection the bot has no record of.

    Telegram sends the business_connection update only once, so if the bot was offline
    (or crashing) at that moment, the user is never saved and every business message
    is silently dropped. Fetching the connection on demand recovers from that.
    """
    connection_id = get_text_hash(business_connection_id)
    owner = repo.users.get_by_connection(connection_id)
    if owner is not None:
        return not _allowed or owner.id in _allowed

    try:
        bc = await bot.get_business_connection(business_connection_id=business_connection_id)
    except Exception as e:
        logging.error(f"Could not fetch business connection: {e}")
        return False

    if not bc.is_enabled:
        return False
    if _allowed and bc.user.id not in _allowed:
        logging.warning(f"Business connection owner {bc.user.id} is not in ALLOWED_IDS")
        return False

    repo.users.add(UserData(id=bc.user.id, connection_id=connection_id, language=bc.user.language_code))
    logging.info("Restored missed business connection for user %s", bc.user.id)
    return True


class UsersMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[Update, Dict[str, Any]], Awaitable[Any]], event: Update,
                       data: Dict[str, Any]) -> Any:
        business_connection_id = data["event_context"].business_connection_id
        if business_connection_id is not None and event.business_connection is None:
            if not await _restore_connection(data["repo"], data["bot"], business_connection_id):
                return None

        return await handler(event, data)
