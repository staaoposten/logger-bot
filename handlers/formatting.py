import html
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from time import time

from aiogram.utils.i18n import gettext as _


def plain(value):
    return html.unescape(re.sub(r"<[^>]*>", "", value))


def preview(text, limit):
    value = plain(text)
    if len(value) > limit:
        value = value[:limit - 1] + "…"
    return html.escape(value, quote=False)


def author(chat, sender=None):
    username = chat.username
    if not username and sender and sender.id == chat.id:
        username = sender.username
    target = f"https://t.me/{username}" if username else f"tg://user?id={chat.id}"
    name = chat.full_name or (f"@{username}" if username else str(chat.id))
    name = " ".join(name.splitlines())
    return f'<a href="{html.escape(target)}">{html.escape(name)}</a>'


def edit_spans(before, after):
    left, right = (re.findall(r"\w+|\s+|[^\w\s]", value) for value in (before, after))
    for op, i, j, k, l in SequenceMatcher(None, left, right).get_opcodes():
        if op != "replace":
            yield op, "".join(left[i:j]), "".join(right[k:l])
            continue
        old_start, new_start = i, k
        for x, y in zip(range(i, j), range(k, l)):
            a, b = left[x], right[y]
            if not (re.fullmatch(r"\w+", a) and re.fullmatch(r"\w+", b)):
                continue
            letters = SequenceMatcher(None, a, b)
            if letters.ratio() < 0.5:
                continue
            if x > old_start:
                yield op, "".join(left[old_start:x]), "".join(right[new_start:y])
            for change, p, q, r, s in letters.get_opcodes():
                yield change, a[p:q], b[r:s]
            old_start, new_start = x + 1, y + 1
        if old_start < j or new_start < l:
            yield op, "".join(left[old_start:j]), "".join(right[new_start:l])


def versions(old, new, highlight):
    if not highlight:
        return old, new
    before, after = plain(old), plain(new)
    if before == after:
        return old, new
    parts = [[], []]
    for count, (op, removed, added) in enumerate(edit_spans(before, after), 1):
        if count > 80:
            return old, new
        for output, span, tag in zip(parts, (removed, added), ("s", "b")):
            value = html.escape(span, quote=False)
            if value and op != "equal":
                value = f"<{tag}>{value}</{tag}>"
            output.append(value)
    return "".join(parts[0]), "".join(parts[1])


def context(repo, message, prefs, cipher, language):
    if not prefs.context:
        return ""
    parts = []
    if message.sent_at:
        stamp = datetime.fromtimestamp(message.sent_at, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        elapsed = max(0, int(time()) - message.sent_at)
        minutes, seconds = divmod(elapsed, 60)
        hours, minutes = divmod(minutes, 60)
        delay = f"{hours:02}:{minutes:02}:{seconds:02}"
        parts.append(_("Sent {time}", locale=language).format(time=stamp) + f" · +{delay}")
    if message.reply_id:
        parent = repo.messages.get(message.reply_id, message.connection_id, message.chat_id)
        if parent and parent.message and not expired(parent, prefs):
            excerpt = preview(cipher.decrypt(parent.message), 140)
            parts.append(_("Reply to {text}", locale=language).format(text=excerpt))
    return "\n<i>" + "\n".join(parts) + "</i>" if parts else ""


def expired(message, prefs):
    return prefs.retention and message.stored_at <= time() - prefs.retention * 86400


def quote(text):
    if not text:
        return ""
    if "<blockquote" in text:
        text = preview(text, 3500)
    return f"<blockquote expandable>{text}</blockquote>"


async def deliver_text(bot, owner, text):
    if len(text) <= 4000:
        await bot.send_message(chat_id=owner, text=text)
        return
    header, _, body = text.partition("\n")
    await bot.send_message(chat_id=owner, text=header)
    value = plain(body.replace("<blockquote expandable>", "\n").replace("</blockquote>", "\n"))
    for start in range(0, len(value), 3900):
        await bot.send_message(chat_id=owner, text=value[start:start + 3900], parse_mode=None)
