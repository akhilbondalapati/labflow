from datetime import date

from pydantic import BaseModel, Field


class Period(BaseModel):
    """The days a response covers, in UTC. Both ends are included."""

    start_date: date
    end_date: date


class Page[T](BaseModel):
    """Part of a list. Repeat the request with `after=next_after` for the next part."""

    items: list[T]
    next_after: int | None = Field(description="null on the last page")
