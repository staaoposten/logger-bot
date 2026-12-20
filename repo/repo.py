from time import time

from sqlalchemy import create_engine, inspect, insert, select, update
from sqlalchemy.schema import CreateColumn
from sqlalchemy.orm import sessionmaker

from repo.modules.base import Base
from repo.modules.messages import MessageData, MessagesRepo, message_key
from repo.modules.settings import ChatSettings, SettingsRepo
from repo.modules.users import UserData, UsersRepo


class Repo:
    def __init__(self, username: str, password: str, ip: str, port: int, db: str) -> None:
        self.engine = create_engine(f'mysql+pymysql://{username}:{password}@{ip}:{port}/{db}', pool_pre_ping=True, pool_recycle=3600)

        self._Session = sessionmaker(bind=self.engine, expire_on_commit=False)

        self._init_schema()

    def _init_schema(self) -> None:
        migrate_chats = not inspect(self.engine).has_table("chat_settings")
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            chat_columns = {c["name"] for c in inspect(connection).get_columns("chat_settings")}
            if "legacy_cleared" not in chat_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE chat_settings ADD COLUMN legacy_cleared BOOLEAN NOT NULL DEFAULT 0"
                )
                connection.execute(update(ChatSettings).where(ChatSettings.excluded.is_(True))
                                   .values(legacy_cleared=True))
            columns = {c["name"] for c in inspect(connection).get_columns("messages")}
            for name in ("chat_id", "stored_at", "sent_at", "reply_id", "rich_content"):
                if name not in columns:
                    column = CreateColumn(MessageData.__table__.c[name]).compile(dialect=connection.dialect)
                    connection.exec_driver_sql(f"ALTER TABLE messages ADD COLUMN {column}")
            connection.execute(update(MessageData).where(MessageData.stored_at.is_(None))
                               .values(stored_at=int(time())))
            message_key.create(connection, checkfirst=True)
            if migrate_chats:
                chats = (select(MessageData.connection_id, MessageData.chat_id)
                         .join(UserData, MessageData.connection_id == UserData.connection_id)
                         .where(MessageData.chat_id.is_not(None)).distinct())
                connection.execute(insert(ChatSettings).from_select(["connection_id", "chat_id"], chats))

    @property
    def settings(self) -> SettingsRepo:
        return SettingsRepo(self._Session)

    @property
    def users(self) -> UsersRepo:
        return UsersRepo(s=self._Session)

    @property
    def messages(self) -> MessagesRepo:
        return MessagesRepo(s=self._Session)
