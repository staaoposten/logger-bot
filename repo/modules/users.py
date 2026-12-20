from sqlalchemy import BigInteger, Column, String, delete, select

from repo.modules.base import Base, BaseRepo
from repo.modules.messages import MessageData


class UserData(Base):
    __tablename__ = 'users'

    id = Column(BigInteger, primary_key=True)
    connection_id = Column(String(1028), unique=True)
    channel_id = Column(BigInteger)
    language = Column(String(4), default="en")


class UsersRepo(BaseRepo):
    def get(self, id: int) -> UserData | None:
        with self._s.begin() as s:
            return s.get(UserData, id)

    def get_by_connection(self, connection_id: str) -> UserData | None:
        with self._s.begin() as s:
            return s.scalar(select(UserData).filter_by(connection_id=connection_id))

    def add(self, user: UserData) -> bool:
        with self._s.begin() as s:
            current = s.get(UserData, user.id)
            if current is None:
                s.add(user)
                return True
            if current.connection_id != user.connection_id:
                s.execute(delete(MessageData).where(MessageData.connection_id == current.connection_id))
                current.connection_id = user.connection_id
            return False

    def disconnect(self, user_id: int, connection_id: str) -> bool:
        with self._s.begin() as s:
            user = s.get(UserData, user_id)
            if user is None or user.connection_id != connection_id:
                return False
            s.execute(delete(MessageData).where(MessageData.connection_id == connection_id))
            s.delete(user)
            return True
