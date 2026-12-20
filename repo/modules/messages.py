from time import time

from sqlalchemy import BigInteger, Boolean, Column, Index, Integer, String, Text, delete, select
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.exc import IntegrityError

from repo.modules.base import Base, BaseRepo


class MessageData(Base):
    __tablename__ = 'messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    connection_id = Column(String(4112))
    chat_id = Column(BigInteger)
    message_id = Column(BigInteger)
    message = Column(Text, default=None)
    stored_at = Column(BigInteger, default=lambda: int(time()))
    sent_at = Column(BigInteger)
    reply_id = Column(BigInteger)
    rich_content = Column(Text().with_variant(MEDIUMTEXT(), "mysql"))

    is_sticker = Column(Boolean, default=False)
    is_media = Column(Boolean, default=False)
    sticker = Column(Text, default=None)
    media = Column(Text, default=None)
    media_type = Column(Text, default=None)


message_key = Index("uq_messages_connection_chat_message", MessageData.connection_id,
                    MessageData.chat_id, MessageData.message_id, unique=True,
                    mysql_length={"connection_id": 64})


class Activity(Base):
    __tablename__ = "activity"

    connection_id = Column(String(64), primary_key=True)
    chat_id = Column(BigInteger, primary_key=True)
    day = Column(Integer, primary_key=True)
    received = Column(Integer, default=0)
    edited = Column(Integer, default=0)
    deleted = Column(Integer, default=0)
    media = Column(Integer, default=0)


def record(session, message, event):
    key = (message.connection_id, message.chat_id, int(time()) // 86400)
    row = session.get(Activity, key)
    if row is None:
        row = Activity(connection_id=key[0], chat_id=key[1], day=key[2])
        session.add(row)
    setattr(row, event, (getattr(row, event) or 0) + 1)
    if event == "received" and (message.is_media or message.is_sticker):
        row.media = (row.media or 0) + 1


class MessagesRepo(BaseRepo):
    def add(self, message: MessageData) -> bool:
        try:
            with self._s.begin() as s:
                s.add(message)
                s.flush()
                record(s, message, "received")
            return True
        except IntegrityError:
            if self.get(message.message_id, message.connection_id, message.chat_id) is None:
                raise
            return False

    def get(self, message_id: int, connection_id: str, chat_id: int) -> MessageData | None:
        with self._s.begin() as s:
            return s.scalar(select(MessageData).filter_by(
                connection_id=connection_id, chat_id=chat_id, message_id=message_id
            ))

    def for_event(self, message_id: int, connection_id: str, chat_id: int, *, private: bool) -> MessageData | None:
        message = self.get(message_id, connection_id, chat_id)
        if message is not None or not private or message_id <= 0:
            return message

        with self._s.begin() as s:
            matches = s.scalars(select(MessageData).filter_by(
                connection_id=connection_id, message_id=message_id
            ).limit(2)).all()
            if len(matches) == 1 and matches[0].chat_id is None:
                return matches[0]
        return None

    def update(self, message: MessageData) -> None:
        with self._s.begin() as s:
            s.add(message)
            record(s, message, "edited")

    def delete(self, message: MessageData) -> None:
        with self._s.begin() as s:
            removed = s.execute(delete(MessageData).where(MessageData.id == message.id,
                                                          MessageData.connection_id == message.connection_id))
            if removed.rowcount:
                record(s, message, "deleted")
