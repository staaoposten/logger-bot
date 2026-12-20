import asyncio
import logging
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import ExceptionTypeFilter
from aiogram.types import BusinessConnection, BotCommand, ErrorEvent
from aiogram.utils.i18n import gettext as _, I18n, SimpleI18nMiddleware

from middlewares.whitelist import WhitelistMiddleware
from handlers.menu import menu_route, open_menu
from handlers.deleting import message_delete_route
from handlers.edit import message_edit_route
from handlers.receive import message_receive_route
from middlewares.user_check import UsersMiddleware
from repo import Repo
from repo.modules.users import UserData
from utils.config import config
from utils.encryptor import get_text_hash

logging.basicConfig(level=logging.INFO,
                    format="[%(asctime)s][%(levelname)s][%(funcName)s][%(module)s][%(lineno)d] - %(message)s")

dp = Dispatcher()
i18n = I18n(path="locales", default_locale="en", domain="messages")

dp.update.outer_middleware(WhitelistMiddleware())
dp.update.middleware(SimpleI18nMiddleware(i18n=i18n))
dp.update.middleware(UsersMiddleware())

dp.include_routers(menu_route, message_receive_route, message_edit_route, message_delete_route)

repo = Repo(
    username=config.DATABASE.username,
    password=config.DATABASE.password,
    ip=config.DATABASE.ip,
    port=config.DATABASE.port,
    db=config.DATABASE.db,
)

dp["repo"] = repo


@dp.business_connection()
async def connection_handler(bc: BusinessConnection, bot: Bot) -> None:
    connection_id = get_text_hash(bc.id)

    if not bc.is_enabled:
        if repo.users.disconnect(bc.user.id, connection_id):
            await bot.send_message(chat_id=bc.user.id, text=_("Disconnected. Your saved data has been cleared."))
        return

    user = UserData(id=bc.user.id, connection_id=connection_id, language=bc.user.language_code)
    if repo.users.add(user):
        await open_menu(bot, repo, bc.user.id)


async def expire_messages():
    while True:
        try:
            await asyncio.to_thread(repo.settings.expire)
        except Exception:
            logging.exception("Could not expire messages")
        await asyncio.sleep(3600)


@dp.error(ExceptionTypeFilter(TelegramForbiddenError))
async def error_handler(event: ErrorEvent) -> None:
    logging.error(f"Response was not send to the user because of: {event.exception}")


async def main() -> None:
    session = None
    if config.BOT.api_server != "n":
        session = AiohttpSession(
            api=TelegramAPIServer.from_base(config.BOT.api_server, is_local=config.BOT.is_api_local)
        )
        logging.info(f"Using custom Telegram API server: {config.BOT.api_server} [local: {config.BOT.is_api_local}]")

    bot = Bot(
        token=config.BOT.token,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview_is_disabled=True
        ),
        session=session
    )

    for locale, titles in (
        (None, ("Open menu", "Chat notifications", "Statistics", "Privacy and storage")),
        ("en", ("Open menu", "Chat notifications", "Statistics", "Privacy and storage")),
        ("ru", ("Открыть меню", "Уведомления чатов", "Статистика", "Конфиденциальность и хранение")),
        ("uk", ("Відкрити меню", "Сповіщення чатів", "Статистика", "Конфіденційність і зберігання")),
    ):
        commands = [BotCommand(command=cmd, description=title)
                    for cmd, title in zip(("menu", "chats", "stats", "privacy"), titles)]
        await bot.set_my_commands(commands=commands, language_code=locale)

    cleanup = asyncio.create_task(expire_messages())
    try:
        await dp.start_polling(bot)
    finally:
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
