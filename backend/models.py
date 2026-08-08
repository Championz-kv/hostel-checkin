import uuid
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, UniqueConstraint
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
    roll_no = Column(String(30), unique=True, index=True, nullable=False)
    name = Column(String(100), nullable=False)
    mobile_no = Column(String(15), nullable=False)
    room_no = Column(String(20), nullable=False)
    password_hash = Column(String(200), nullable=False)

    admin = relationship("Admin", back_populates="students")
    scans = relationship("ScanLog", back_populates="student", cascade="all, delete-orphan")


class CheckSession(Base):
    """A single 'entry' representing one QR (e.g. 'morning-out, Aug 3'), owned by one admin."""
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("admins.id"), nullable=False)
    label = Column(String(100), nullable=False)          # e.g. "Morning out - 03 Aug 2026"
    session_type = Column(String(20), nullable=False)     # "out" or "in"
    date = Column(String(10), nullable=False)             # "2026-08-03"
    qr_token = Column(String(64), unique=True, index=True, default=gen_token, nullable=False)
    status = Column(String(10), default="active")         # active / closed
    created_at = Column(DateTime, default=datetime.utcnow)

    admin = relationship("Admin", back_populates="sessions")
    scans = relationship("ScanLog", back_populates="session")


class ScanLog(Base):
    __tablename__ = "scan_logs"
    __table_args__ = (UniqueConstraint("student_id", "session_id", name="uq_student_session"),)

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
    status = Column(String(15), default="success")  # success / duplicate / invalid

    student = relationship("Student", back_populates="scans")
    session = relationship("CheckSession", back_populates="scans")
