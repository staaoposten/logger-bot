from time import time

from sqlalchemy import BigInteger, Boolean, Column, Integer, String, Text, delete, func, select, update

from repo.modules.base import Base
from repo.modules.messages import Activity, MessageData


class Preferences(Base):
    __tablename__ = "preferences"

    connection_id = Column(String(64), primary_key=True)
    paused = Column(Boolean, nullable=False, default=False)
    highlight = Column(Boolean, nullable=False, default=True)
    context = Column(Boolean, nullable=False, default=True)
    retention = Column(Integer, nullable=False, default=0)


class ChatSettings(Base):
    __tablename__ = "chat_settings"

    connection_id = Column(String(64), primary_key=True)
    chat_id = Column(BigInteger, primary_key=True)
    label = Column(Text)
    profile = Column(Text)
    last_seen = Column(BigInteger, default=0)
    excluded = Column(Boolean, nullable=False, default=False)
    legacy_cleared = Column(Boolean, nullable=False, default=False, server_default="0")
    edits = Column(Boolean, nullable=False, default=True)
    deletions = Column(Boolean, nullable=False, default=True)
    incoming = Column(Boolean, nullable=False, default=False)
    profiles = Column(Boolean, nullable=False, default=False)


def clear_connection(session, cid):
    for model in (MessageData, Activity, ChatSettings, Preferences):
        session.execute(delete(model).where(model.connection_id == cid))


class SettingsRepo:
    def __init__(self, sessions):
        self.sessions = sessions

    def preferences(self, cid):
        with self.sessions.begin() as s:
            prefs = s.get(Preferences, cid)
            if prefs is None:
                prefs = Preferences(connection_id=cid)
                s.add(prefs)
            return prefs

    def chat(self, cid, chat_id, *, create=False):
        with self.sessions.begin() as s:
            chat = s.get(ChatSettings, (cid, chat_id))
            if chat is None and create:
                chat = ChatSettings(connection_id=cid, chat_id=chat_id)
                s.add(chat)
            return chat

    def active(self, cid, chat_id):
        prefs = self.preferences(cid)
        if prefs.paused:
            return None
        chat = self.chat(cid, chat_id, create=True)
        if not chat.excluded:
            return prefs, chat

    def chats(self, cid, offset, limit):
        with self.sessions.begin() as s:
            return s.scalars(select(ChatSettings).filter_by(connection_id=cid)
                             .order_by(ChatSettings.last_seen.desc(), ChatSettings.chat_id)
                             .offset(offset).limit(limit)).all()

    def save(self, settings):
        with self.sessions.begin() as s:
            s.add(settings)

    def totals(self, cid, days=0, chat_id=None):
        counters = (Activity.received, Activity.edited, Activity.deleted, Activity.media)
        query = select(*(func.coalesce(func.sum(c), 0) for c in counters)).where(Activity.connection_id == cid)
        if days:
            query = query.where(Activity.day >= int(time()) // 86400 - days + 1)
        if chat_id is not None:
            query = query.where(Activity.chat_id == chat_id)
        with self.sessions.begin() as s:
            return tuple(s.execute(query).one())

    def storage(self, cid):
        with self.sessions.begin() as s:
            return s.scalar(select(func.count()).select_from(MessageData).filter_by(connection_id=cid))

    def clear(self, cid, chat_id=None):
        with self.sessions.begin() as s:
            for model in (MessageData, Activity):
                query = delete(model).where(model.connection_id == cid)
                if chat_id is not None:
                    query = query.where(model.chat_id == chat_id)
                s.execute(query)
            query = update(ChatSettings).where(ChatSettings.connection_id == cid)
            if chat_id is not None:
                query = query.where(ChatSettings.chat_id == chat_id)
            s.execute(query.values(label=None, profile=None, last_seen=0, legacy_cleared=True))

    def expire(self, cid=None):
        with self.sessions.begin() as s:
            query = select(Preferences).where(Preferences.retention > 0)
            if cid is not None:
                query = query.where(Preferences.connection_id == cid)
            for prefs in s.scalars(query):
                cutoff = int(time()) - prefs.retention * 86400
                s.execute(delete(MessageData).where(MessageData.connection_id == prefs.connection_id,
                                                    MessageData.stored_at <= cutoff))
                s.execute(update(ChatSettings).where(ChatSettings.connection_id == prefs.connection_id,
                                                     ChatSettings.last_seen <= cutoff)
                          .values(label=None, profile=None))
