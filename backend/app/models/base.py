from datetime import datetime
from typing import Annotated

from sqlalchemy import BigInteger, DateTime, Identity, Integer, MetaData, SmallInteger, Text, func
from sqlalchemy.orm import DeclarativeBase, mapped_column

# Fixed names let a migration change a constraint, and let an error say which rule failed.
NAMING = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    # Text rather than varchar(n): PostgreSQL stores both the same way, and a length limit
    # is a rule that belongs in a check constraint if it is needed at all.
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}  # noqa: RUF012


SmallId = Annotated[int, mapped_column(SmallInteger, Identity(always=True), primary_key=True)]
IntId = Annotated[int, mapped_column(Integer, Identity(always=True), primary_key=True)]
BigId = Annotated[int, mapped_column(BigInteger, Identity(always=True), primary_key=True)]
CreatedAt = Annotated[datetime, mapped_column(server_default=func.now())]

# For columns in composite foreign keys, whose type SQLAlchemy does not copy from the target.
SmallRef = Annotated[int, mapped_column(SmallInteger)]
BigRef = Annotated[int, mapped_column(BigInteger)]
