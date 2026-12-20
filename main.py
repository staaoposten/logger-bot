import asyncio
import html
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode, ContentType
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import ExceptionTypeFilter
from aiogram.types import BusinessConnection, Message, BotCommand, ErrorEvent, User
from aiogram.utils.i18n import gettext as _, I18n, SimpleI18nMiddleware

from middlewares.whitelist import WhitelistMiddleware
from filters.ContentTypeFilter import ContentTypeFilter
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

dp.include_routers(message_receive_route, message_edit_route, message_delete_route)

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
            await bot.send_message(chat_id=bc.user.id, text=_("⚠ All your data was cleared because of disconnecting"))
        return

    user = UserData(id=bc.user.id, connection_id=connection_id, language=bc.user.language_code)
    if repo.users.add(user):
        await send_welcome(bc.user, bot)


@dp.message(ContentTypeFilter(ContentType.TEXT))
async def welcome_message(msg: Message, bot: Bot) -> None:
    if msg.from_user:
        await send_welcome(msg.from_user, bot)


async def send_welcome(user: User, bot: Bot) -> None:
    text = _("Hello, <b><a href='tg://user?id={user_id}'>{name}</a></b>!"
             "\nI will help you to log editing and deleting messages done by another users!"
             "\n\n<a href='https://github.com/staaoposten/logger-bot'>Source code</a>").format(
        name=html.escape(user.full_name),
        user_id=user.id)

    await bot.send_photo(chat_id=user.id,
                         caption=text,
                         photo="https://omeba-work.com/screenshoot/fc36db79d525fb040fbad9c8039c8dca.jpg")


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

    await bot.set_my_commands(
        commands=[
            BotCommand(command="start", description="Short information about bot capabilities"),
        ],
        language_code="en"
    )
    await bot.set_my_commands(
        commands=[
            BotCommand(command="start", description="Краткая информация о возможностях бота")
        ],
        language_code="ru"
    )
    await bot.set_my_commands(
        commands=[
            BotCommand(command="start", description="Швидка довідка о можливостях бота")
        ],
        language_code="uk"
    )

    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
