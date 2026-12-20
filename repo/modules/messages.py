from sqlalchemy import BigInteger, Boolean, Column, Index, Integer, String, Text, select
from sqlalchemy.exc import IntegrityError

from repo.modules.base import Base, BaseRepo


class MessageData(Base):
    __tablename__ = 'messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    connection_id = Column(String(4112))
    chat_id = Column(BigInteger)
    message_id = Column(BigInteger)
    message = Column(Text, default=None)

    is_sticker = Column(Boolean, default=False)
    is_media = Column(Boolean, default=False)
    sticker = Column(Text, default=None)
    media = Column(Text, default=None)
    media_type = Column(Text, default=None)


message_key = Index("uq_messages_connection_chat_message", MessageData.connection_id,
                    MessageData.chat_id, MessageData.message_id, unique=True,
                    mysql_length={"connection_id": 64})


class MessagesRepo(BaseRepo):
    def add(self, message: MessageData) -> None:
        try:
            with self._s.begin() as s:
                s.add(message)
        except IntegrityError:
            if self.get(message.message_id, message.connection_id, message.chat_id) is None:
                raise

    def get(self, message_id: int, connection_id: str, chat_id: int) -> MessageData | None:
        with self._s.begin() as s:
            return s.scalar(select(MessageData).filter_by(
                connection_id=connection_id, chat_id=chat_id, message_id=message_id
            ))

    def update(self, message: MessageData) -> None:
        with self._s.begin() as s:
            s.add(message)

    def delete(self, message: MessageData) -> None:
        with self._s.begin() as s:
            s.delete(message)
