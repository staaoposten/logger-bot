from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from repo.modules.base import Base
from repo.modules.messages import MessagesRepo, message_key
from repo.modules.users import UsersRepo


class Repo:
    def __init__(self, username: str, password: str, ip: str, port: int, db: str) -> None:
        self.engine = create_engine(f'mysql+pymysql://{username}:{password}@{ip}:{port}/{db}', pool_pre_ping=True, pool_recycle=3600)

        self._Session = sessionmaker(bind=self.engine, expire_on_commit=False)

        self._init_schema()

    def _init_schema(self) -> None:
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            columns = inspect(connection).get_columns("messages")
            if not any(column["name"] == "chat_id" for column in columns):
                connection.exec_driver_sql("ALTER TABLE messages ADD COLUMN chat_id BIGINT")
            message_key.create(connection, checkfirst=True)

    @property
    def users(self) -> UsersRepo:
        return UsersRepo(s=self._Session)

    @property
    def messages(self) -> MessagesRepo:
        return MessagesRepo(s=self._Session)
