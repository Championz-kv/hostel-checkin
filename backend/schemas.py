from pydantic import BaseModel
from datetime import datetime


class StudentRegister(BaseModel):
    roll_no: str
    name: str
    mobile_no: str
    room_no: str
    password: str


class StudentLogin(BaseModel):
    roll_no: str
    password: str


class StudentOut(BaseModel):
    id: int
    roll_no: str
    name: str
    mobile_no: str
    room_no: str

    class Config:
        from_attributes = True


class StudentUpdate(BaseModel):
    name: str
    mobile_no: str
    room_no: str
    # roll_no intentionally not editable here to avoid orphaning past scan history under a new key


class SessionCreate(BaseModel):
    label: str
    session_type: str  # "out" or "in"
    date: str           # "YYYY-MM-DD"


class ScanRequest(BaseModel):
    qr_token: str
    roll_no: str
    password: str


class ScanResponse(BaseModel):
    status: str          # success / duplicate / invalid
    message: str
    name: str | None = None
    timestamp: datetime | None = None


class LogEntry(BaseModel):
    name: str
    roll_no: str
    mobile_no: str
    room_no: str
    timestamp: datetime
    status: str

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
