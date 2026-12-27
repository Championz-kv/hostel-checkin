from datetime import datetime, timezone
from typing import Annotated

from pydantic import BaseModel, PlainSerializer

# The database holds UTC without a zone. Say so when sending it, so browsers show local time.
UTCDatetime = Annotated[datetime, PlainSerializer(lambda d: d.replace(tzinfo=timezone.utc).isoformat())]


class StudentRegister(BaseModel):
    name: str
    password: str
    roll_no: str | None = None
    mobile_no: str | None = None
    room_no: str | None = None


class StudentLogin(BaseModel):
    roll_no: str
    password: str


class StudentOut(BaseModel):
    id: int
    roll_no: str | None = None
    name: str
    mobile_no: str | None = None
    room_no: str | None = None
    state: str

    class Config:
        from_attributes = True


class StudentUpdate(BaseModel):
    name: str
    mobile_no: str | None = None
    room_no: str | None = None


class StudentSelfUpdate(BaseModel):
    # roll_no + password identify and authenticate the student (same as login).
    roll_no: str
    password: str
    # What they may change. Name, room and in/out state are deliberately absent.
    new_roll_no: str | None = None
    new_mobile_no: str | None = None
    new_password: str | None = None


class SessionCreate(BaseModel):
    label: str
    date: str           # "YYYY-MM-DD"


class ScanRequest(BaseModel):
    qr_token: str
    roll_no: str
    password: str


class ScanResponse(BaseModel):
    status: str          # success / duplicate / invalid
    message: str
    name: str | None = None
    entry_type: str | None = None
    timestamp: UTCDatetime | None = None


class LogEntry(BaseModel):
    name: str
    roll_no: str | None = None
    mobile_no: str | None = None
    room_no: str | None = None
    timestamp: UTCDatetime
    status: str
    entry_type: str | None = None

    class Config:
        from_attributes = True


class AdminLogin(BaseModel):
    username: str
    password: str


class AdminCreate(BaseModel):
    username: str
    name: str
    password: str


class AdminOut(BaseModel):
    id: int
    username: str
    name: str
    is_master: bool

    class Config:
        from_attributes = True
