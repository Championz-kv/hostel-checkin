import uuid
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from database import Base


def gen_token():
    return uuid.uuid4().hex


class Admin(Base):
    __tablename__ = "admins"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    name = Column(String(100), nullable=False)
    password_hash = Column(String(200), nullable=False)
    is_master = Column(Boolean, default=False)
    session_token = Column(String(64), unique=True, nullable=True)  # set on login, cleared on logout

    students = relationship("Student", back_populates="admin")
    sessions = relationship("CheckSession", back_populates="admin")


class Student(Base):
    __tablename__ = "students"

    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("admins.id"), nullable=False)
    roll_no = Column(String(30), unique=True, index=True, nullable=True)
    name = Column(String(100), nullable=False)
    mobile_no = Column(String(15), nullable=True)
    room_no = Column(String(20), nullable=True)
    password_hash = Column(String(200), nullable=False)
    password_salt = Column(String(64), nullable=False)    # fixed per student, so editing roll_no can't break login
    state = Column(String(3), nullable=False, default="in")  # where the student is now: "in" / "out"
    last_scan_at = Column(DateTime, nullable=True)        # used to ignore accidental double scans

    admin = relationship("Admin", back_populates="students")
    scans = relationship("ScanLog", back_populates="student", cascade="all, delete-orphan")


class CheckSession(Base):
    """A single 'entry' representing one QR (e.g. 'Main gate, Aug 3'), owned by one admin."""
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("admins.id"), nullable=False)
    label = Column(String(100), nullable=False)          # e.g. "Main gate - 03 Aug 2026"
    date = Column(String(10), nullable=False)             # "2026-08-03"
    qr_token = Column(String(64), unique=True, index=True, default=gen_token, nullable=False)
    status = Column(String(10), default="active")         # active / closed
    created_at = Column(DateTime, default=datetime.utcnow)

    admin = relationship("Admin", back_populates="sessions")
    scans = relationship("ScanLog", back_populates="session", cascade="all, delete-orphan")


class ScanLog(Base):
    __tablename__ = "scan_logs"
    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
    status = Column(String(15), default="success")  # success / duplicate / invalid
    entry_type = Column(String(3), nullable=True)   # "in" / "out": what this scan did

    student = relationship("Student", back_populates="scans")
    session = relationship("CheckSession", back_populates="scans")
