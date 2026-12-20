import html

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import gettext as _

from handlers.receive import chat_label
from repo import Repo

menu_route = Router()
PAGE_SIZE = 6
PERIODS = (1, 7, 30, 0)
RETENTION = (1, 7, 30, 90, 0)


def connection_help():
    return _("Connect this bot in Telegram Business settings, then open /menu.")


def state(value):
    return _("On") if value else _("Off")


def duration(days):
    if not days:
        return _("Forever")
    if days == 1:
        return _("24 hours")
    return _("{days} days").format(days=days)


def render(bot, repo, user, action):
    cid = user.connection_id
    settings = repo.settings
    prefs = settings.preferences(cid)
    rows = []

    def button(label, route):
        return InlineKeyboardButton(text=label, callback_data=f"m:{cid[:12]}:{route}")

    def row(label, route):
        rows.append([button(label, route)])

    def switch(label, enabled, route):
        row(f"{label} · {state(enabled)}", route)

    page, *args = action.split(":")
    if page == "toggle" and args[0] in ("context", "highlight"):
        field = args[0]
        setattr(prefs, field, not getattr(prefs, field))
        settings.save(prefs)
        page = "menu"
    if page in ("pause", "resume"):
        prefs.paused = page == "pause"
        settings.save(prefs)
        page = "privacy"
    if page == "erase":
        settings.clear(cid)
        page = "privacy"
    if page == "save_days" and int(args[0]) in RETENTION:
        prefs.retention = int(args[0])
        settings.save(prefs)
        settings.expire(cid)
        page = "privacy"

    if page == "menu":
        status = _("Paused") if prefs.paused else _("Active")
        text = f"<b>Logger</b> · {status}\n\n" + _("Choose a chat to change its alerts.")
        rows.append([button(_("Chats"), "chats"), button(_("Statistics"), "stats")])
        switch(_("Highlight edits"), prefs.highlight, "toggle:highlight")
        switch(_("Time and reply context"), prefs.context, "toggle:context")
        row(_("Privacy and storage"), "privacy")
        rows.append([InlineKeyboardButton(text=_("Source code"), url="https://github.com/staaoposten/logger-bot")])

    elif page == "chats":
        offset = int(args[0]) if args else 0
        if not 0 <= offset <= 1000000:
            raise ValueError
        chats = settings.chats(cid, offset, PAGE_SIZE + 1)
        text = "<b>" + _("Chats") + "</b>\n" + _("Select a chat or use /chat with its numeric ID.")
        if not chats:
            text += "\n" + _("New chats appear after the first incoming message.")
        for chat in chats[:PAGE_SIZE]:
            label = chat_label(bot, chat)[:44]
            if chat.excluded:
                label += " · " + _("Excluded")
            row(label, f"chat:{chat.chat_id}")
        nav = []
        if offset:
            nav.append(button("‹", f"chats:{max(0, offset - PAGE_SIZE)}"))
        if len(chats) > PAGE_SIZE:
            nav.append(button("›", f"chats:{offset + PAGE_SIZE}"))
        if nav:
            rows.append(nav)

    elif page in ("chat", "change", "exclude", "block", "include", "forget", "purge"):
        chat_id = int(args[0])
        chat = settings.chat(cid, chat_id)
        if chat is None:
            raise ValueError
        if page == "change":
            field = args[1]
            if field not in ("edits", "deletions", "incoming", "profiles") or chat.excluded:
                raise ValueError
            setattr(chat, field, not getattr(chat, field))
            if field == "profiles":
                chat.profile = None
            settings.save(chat)
        if page in ("block", "include"):
            chat.excluded = page == "block"
            settings.save(chat)
        if page in ("block", "purge"):
            settings.clear(cid, chat_id)
            chat = settings.chat(cid, chat_id)
        label = html.escape(chat_label(bot, chat))
        text = f'<b><a href="tg://user?id={chat_id}">{label}</a></b> · <code>{chat_id}</code>'
        if page in ("exclude", "forget"):
            text += "\n" + _("Delete this chat’s saved messages, profile and statistics?")
            if page == "exclude":
                text += "\n" + _("Logging will stop until you include it again.")
            route = "block" if page == "exclude" else "purge"
            row(_("Confirm"), f"{route}:{chat_id}")
            row(_("Cancel"), f"chat:{chat_id}")
        elif chat.excluded:
            text += "\n" + _("Excluded")
            row(_("Include chat"), f"include:{chat_id}")
        else:
            text += "\n" + _("Muting alerts keeps logging enabled.")
            if chat.profiles:
                text += "\n" + _("Profile checks start with the next incoming message.")
            for field, title in (("edits", _("Edits")), ("deletions", _("Deletions")),
                                 ("incoming", _("New messages")), ("profiles", _("Profile changes"))):
                switch(title, getattr(chat, field), f"change:{chat_id}:{field}")
            row(_("Statistics"), f"stats:0:{chat_id}")
            rows.append([button(_("Clear chat"), f"forget:{chat_id}"),
                         button(_("Exclude chat"), f"exclude:{chat_id}")])
        row(_("Chats"), "chats")

    elif page == "stats":
        days = int(args[0]) if args else 0
        if days not in PERIODS:
            raise ValueError
        chat_id = int(args[1]) if len(args) > 1 else None
        suffix = ""
        title = _("Statistics")
        if chat_id is not None:
            chat = settings.chat(cid, chat_id)
            if chat is None:
                raise ValueError
            title += " · " + html.escape(chat_label(bot, chat))
            suffix = f":{chat_id}"
        periods = dict(zip(PERIODS, (_("Today"), _("7 days"), _("30 days"), _("All time"))))
        text = f"<b>{title}</b>\n{periods[days]} · UTC\n"
        counts = settings.totals(cid, days, chat_id)
        for label, count in zip((_("Received"), _("Edits"), _("Deletions"), _("Media")), counts):
            text += f"\n{label}  <b>{count}</b>"
        rows.append([button(label, f"stats:{d}{suffix}") for d, label in periods.items()])
        if chat_id is not None:
            row(_("Chat settings"), f"chat:{chat_id}")

    elif page in ("privacy", "storage"):
        text = "<b>" + _("Privacy and storage") + "</b>\n"
        text += _("Stored messages · {count}").format(count=settings.storage(cid))
        text += "\n" + _("Retention") + " · " + duration(prefs.retention)
        text += "\n\n" + _("Pausing skips new activity. Expiration still runs.")
        row(_("Resume logging") if prefs.paused else _("Pause logging"), "resume" if prefs.paused else "pause")
        row(_("Retention"), "retention")
        row(_("Chat exclusions"), "chats")
        row(_("Clear history"), "clear")

    elif page == "retention":
        text = _("Choose how long to keep messages and inactive profiles. Statistics stay until cleared.")
        for days in RETENTION:
            row(duration(days), f"days:{days}")
        row(_("Cancel"), "privacy")

    elif page == "days" and int(args[0]) in RETENTION:
        days = int(args[0])
        text = duration(days)
        if days:
            text += "\n" + _("Older data will be removed immediately. Apply this setting?")
        row(_("Apply"), f"save_days:{days}")
        row(_("Cancel"), "retention")

    elif page == "clear":
        text = _("Delete all saved messages, profiles and statistics? Settings and existing Telegram alerts will stay.")
        row(_("Confirm"), "erase")
        row(_("Cancel"), "privacy")
    else:
        raise ValueError

    if page != "menu":
        row(_("Menu"), "menu")
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def open_menu(bot, repo, user_id, action="menu"):
    user = repo.users.get(user_id)
    if user is None:
        await bot.send_message(chat_id=user_id, text=connection_help())
        return
    text, markup = render(bot, repo, user, action)
    await bot.send_message(chat_id=user_id, text=text, reply_markup=markup)


@menu_route.message(Command("start", "menu", "chats", "chat", "stats", "privacy", "pause",
                            "resume", "retention", "storage", "clear", "status"))
async def command_menu(message: Message, command: CommandObject, bot: Bot, repo: Repo):
    if message.chat.type != "private" or not message.from_user or message.chat.id != message.from_user.id:
        return
    action = command.command
    if action in ("start", "status"):
        action = "menu"
    if action == "chat" or (command.command == "start" and (command.args or "").startswith("bizChat")):
        raw = (command.args or "").removeprefix("bizChat")
        if not raw.isdecimal() or len(raw) > 16 or not 0 < int(raw) < 2 ** 52:
            await bot.send_message(chat_id=message.chat.id, text=_("Use /chat followed by a numeric chat ID."))
            return
        user = repo.users.get(message.chat.id)
        if user:
            repo.settings.chat(user.connection_id, int(raw), create=True)
            action = f"chat:{int(raw)}"
    await open_menu(bot, repo, message.chat.id, action)


@menu_route.callback_query()
async def menu_click(query: CallbackQuery, bot: Bot, repo: Repo):
    message = query.message
    user = repo.users.get(query.from_user.id)
    if (not isinstance(message, Message) or message.chat.type != "private" or message.chat.id != query.from_user.id
            or message.business_connection_id or user is None or not (query.data or "").startswith(f"m:{user.connection_id[:12]}:")):
        await query.answer(_("Open /menu again."))
        return
    try:
        text, markup = render(bot, repo, user, query.data.split(":", 2)[2])
    except (ValueError, IndexError, OverflowError):
        await query.answer(_("Open /menu again."))
        return
    await query.answer()
    try:
        await bot.edit_message_text(chat_id=user.id, message_id=message.message_id, text=text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in exc.message:
            raise
