import html
import json

from aiogram.enums import ContentType
from aiogram.types import InputRichMessage, Message

from handlers.media import CAPTION_MEDIA, file_id

STRUCTURED = (ContentType.RICH_MESSAGE, ContentType.CHECKLIST, ContentType.POLL,
              ContentType.CONTACT, ContentType.DICE, ContentType.GAME, ContentType.STORY)
EDITABLE = (ContentType.TEXT, *CAPTION_MEDIA, *STRUCTURED)
RICH_MEDIA = {"photo", "video", "animation", "voice_note", "document", "audio"}


def saved_text(message, cipher):
    if not message.message:
        return ""
    text = cipher.decrypt(message.message)
    if message.chat_id is None and message.is_media:
        return html.escape(text, quote=False)
    return text


def rich_text(node):
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(rich_text(part) for part in node)
    if not isinstance(node, dict):
        return ""
    kind = node.get("type")
    lines = []
    if kind in RICH_MEDIA:
        lines.append(f"[{kind}]")
    for key in ("summary", "text", "alternative_text", "expression", "button"):
        if key in node:
            lines.append(rich_text(node[key]))
    for item in node.get("items", []):
        lines.append(f"{item.get('label', '')} {rich_text(item)}")
    for row in node.get("cells", []):
        lines.append(" | ".join(rich_text(cell) for cell in row))
    for key in ("blocks", "buttons"):
        lines.extend(rich_text(child) for child in node.get(key, []))
    for key in ("caption", "credit", "url"):
        if key in node:
            lines.append(rich_text(node[key]))
    return "\n".join(filter(None, lines))


def replay_rich(payload: str) -> InputRichMessage:
    def convert(node):
        if isinstance(node, list):
            return [convert(child) for child in node]
        if not isinstance(node, dict):
            return node
        kind = node.get("type")
        if kind == "buttons":
            return {"type": "paragraph", "text": rich_text(node)}
        if kind == "button":
            return rich_text(node)
        if kind in RICH_MEDIA and kind in node:
            media = node[kind][-1] if kind == "photo" else node[kind]
            node[kind] = {"type": kind, "media": media["file_id"]}
            if node.pop("has_spoiler", False):
                node[kind]["has_spoiler"] = True
        if "blocks" in node:
            node.pop("label", None)
        return {key: convert(value) for key, value in node.items()}

    return InputRichMessage.model_validate(convert(json.loads(payload)))


def structured_text(msg: Message) -> str:
    if msg.rich_message:
        return rich_text(msg.rich_message.model_dump(mode="json", exclude_none=True)) or "[rich message]"
    if msg.checklist:
        return "\n".join([msg.checklist.title, *(
            f"{'☑' if task.completion_date else '☐'} {task.text}" for task in msg.checklist.tasks
        )])
    if msg.poll:
        return "\n".join([msg.poll.question, *(f"• {o.text} ({o.voter_count})" for o in msg.poll.options)])
    if msg.contact:
        return " ".join(filter(None, (msg.contact.first_name, msg.contact.last_name, msg.contact.phone_number)))
    if msg.dice:
        return f"{msg.dice.emoji} {msg.dice.value}"
    if msg.game:
        return f"{msg.game.title}\n{msg.game.description}"
    if msg.story:
        return f"{msg.story.chat.full_name or msg.story.chat.id} · #{msg.story.id}"
    return ""


def snapshot(msg, message, cipher):
    kind = msg.content_type
    message.is_sticker = kind == ContentType.STICKER
    message.is_media = kind in CAPTION_MEDIA or kind == ContentType.VIDEO_NOTE
    message.media_type = kind.value if kind != ContentType.TEXT else None
    message.sticker = cipher.encrypt(msg.sticker.file_id) if message.is_sticker else None
    message.media = cipher.encrypt(file_id(msg)) if message.is_media else None
    message.rich_content = None
    if msg.rich_message:
        message.rich_content = cipher.encrypt(msg.rich_message.model_dump_json(exclude_none=True))
    text = html.escape(structured_text(msg)[:6000], quote=False) if kind in STRUCTURED else msg.html_text
    message.message = cipher.encrypt(text) if text else None
    return text
