import os
import io
import socket
import csv
import uuid
import hashlib
import re
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, HTTPException, Header, Request
from fastapi.responses import StreamingResponse, FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
import qrcode

from database import Base, engine, get_db, SessionLocal, ON_VERCEL
import models
import schemas
import storage
from migrate import migrate, lock_tables

Base.metadata.create_all(bind=engine)
migrate(engine)  # upgrades an older database in place; does nothing if already up to date
lock_tables(engine)  # blocks Supabase's public API from reading these tables

# A second scan inside this window is ignored, so a double tap or network retry can't flip in/out back.
SCAN_COOLDOWN_SECONDS = 30

IST = timezone(timedelta(hours=5, minutes=30))  # used for times written into CSV files

app = FastAPI(title="Hostel Check-in System")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten this to your actual frontend domain in production
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")


@app.get("/scan")
def serve_student_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "student.html"))


@app.get("/admin")
def serve_admin_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "admin.html"))


def hash_password(password: str, salt: str) -> str:
    # Simple salted hash for the prototype. Swap for passlib/bcrypt before real deployment.
    return hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()


def new_student_password(password: str) -> dict:
    salt = uuid.uuid4().hex
    return {"password_salt": salt, "password_hash": hash_password(password, salt)}


def blank_to_none(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def password_ok(student: models.Student, password: str) -> bool:
    return student.password_hash == hash_password(password, student.password_salt)


def find_student(db: Session, login_id: str, password: str) -> models.Student | None:
    # Students sign in with their roll number. Those who don't have one sign in with their name.
    login_id = login_id.strip()
    if not login_id:
        return None
    student = db.query(models.Student).filter(models.Student.roll_no == login_id).first()
    if student and password_ok(student, password):
        return student
    matches = [
        s for s in db.query(models.Student).filter(
            models.Student.roll_no.is_(None), func.lower(models.Student.name) == login_id.lower()
        ).all()
        if password_ok(s, password)
    ]
    return matches[0] if len(matches) == 1 else None


def check_name_usable(db: Session, name: str, roll_no: str | None, exclude_id: int | None = None):
    # A name used as a login must be unique.
    query = db.query(models.Student).filter(func.lower(models.Student.name) == name.lower())
    if exclude_id is not None:
        query = query.filter(models.Student.id != exclude_id)
    if roll_no:
        query = query.filter(models.Student.roll_no.is_(None))
    if query.first():
        raise HTTPException(
            status_code=400,
            detail="Another student has this name. Give a roll number, or make the name different (e.g. add an initial).",
        )


def student_profile(student: models.Student) -> dict:
    return {
        "name": student.name, "roll_no": student.roll_no, "mobile_no": student.mobile_no,
        "room_no": student.room_no, "state": student.state,
        "login_id": student.roll_no or student.name,
    }


def seed_demo_data():
    db = SessionLocal()
    try:
        if db.query(models.Admin).count() == 0 and ON_VERCEL:
            # A public site gets no default passwords and no demo accounts.
            password = os.environ.get("MASTER_PASSWORD", "")
            if len(password) < 10:
                raise RuntimeError("Set MASTER_PASSWORD (at least 10 characters) in Vercel's environment variables.")
            db.add(models.Admin(
                username="masteradmin", name="Master Admin", is_master=True,
                password_hash=hash_password(password, "masteradmin"),
            ))
            db.commit()
        elif db.query(models.Admin).count() == 0:
            master = models.Admin(
                username="masteradmin", name="Master Admin", is_master=True,
                password_hash=hash_password("master123", "masteradmin"),
            )
            demo = models.Admin(
                username="admin", name="Demo Hostel Admin", is_master=False,
                password_hash=hash_password("admin123", "admin"),
            )
            db.add_all([master, demo])
            db.commit()
            db.refresh(demo)

            dummies = [
                models.Student(admin_id=demo.id, roll_no="CS101", name="Aarav Sharma", mobile_no="9876500001",
                                room_no="A-101", **new_student_password("test123")),
                models.Student(admin_id=demo.id, roll_no="CS102", name="Priya Nair", mobile_no="9876500002",
                                room_no="A-102", **new_student_password("test123")),
            ]
            db.add_all(dummies)
            db.commit()
    finally:
        db.close()


seed_demo_data()


# ---------- Admin auth ----------

def get_current_admin(x_admin_token: str | None = Header(default=None), admin_token: str | None = None,
                       db: Session = Depends(get_db)) -> models.Admin:
    # Accepts the token via header (used by fetch calls) or query param (needed for direct-download links).
    token = x_admin_token or admin_token
    if not token:
        raise HTTPException(status_code=403, detail="Not signed in")
    admin = db.query(models.Admin).filter(models.Admin.session_token == token).first()
    if not admin:
        raise HTTPException(status_code=403, detail="Session expired — please sign in again")
    return admin


def get_current_master(admin: models.Admin = Depends(get_current_admin)) -> models.Admin:
    if not admin.is_master:
        raise HTTPException(status_code=403, detail="Master admin access required")
    return admin


@app.post("/api/admin/login")
def admin_login(data: schemas.AdminLogin, db: Session = Depends(get_db)):
    admin = db.query(models.Admin).filter(models.Admin.username == data.username).first()
    if not admin or admin.password_hash != hash_password(data.password, admin.username):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    admin.session_token = uuid.uuid4().hex
    db.commit()
    return {"token": admin.session_token, "name": admin.name, "username": admin.username, "is_master": admin.is_master}


@app.post("/api/admin/logout")
def admin_logout(admin: models.Admin = Depends(get_current_admin), db: Session = Depends(get_db)):
    admin.session_token = None
    db.commit()
    return {"message": "Signed out"}


# ---------- Student login (public — students aren't admins) ----------

@app.post("/api/students/login")
def login_student(data: schemas.StudentLogin, db: Session = Depends(get_db)):
    student = find_student(db, data.roll_no, data.password)
    if not student:
        raise HTTPException(status_code=401, detail="Invalid roll number or password")
    return student_profile(student)


@app.put("/api/students/me")
def update_own_details(data: schemas.StudentSelfUpdate, db: Session = Depends(get_db)):
    student = find_student(db, data.roll_no, data.password)
    if not student:
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    # A field left out of the request is not changed.
    new_roll = blank_to_none(data.new_roll_no)
    if data.new_roll_no is not None and new_roll != student.roll_no:
        if not new_roll:
            raise HTTPException(status_code=400, detail="Roll number can't be removed, only changed")
        if not re.fullmatch(r"[A-Za-z0-9 _./-]{1,30}", new_roll):
            raise HTTPException(status_code=400, detail="Roll number: up to 30 letters, numbers, spaces or _ . / -")
        if db.query(models.Student).filter(models.Student.roll_no == new_roll).first():
            raise HTTPException(status_code=400, detail="That roll number is already registered")
        student.roll_no = new_roll

    new_mobile = blank_to_none(data.new_mobile_no)
    if data.new_mobile_no is not None and new_mobile != student.mobile_no:
        if new_mobile and not re.fullmatch(r"[0-9+ -]{1,15}", new_mobile):
            raise HTTPException(status_code=400, detail="Mobile number: up to 15 digits, spaces, + or -")
        student.mobile_no = new_mobile

    if data.new_password:
        student.password_hash = hash_password(data.new_password, student.password_salt)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="That roll number is already registered")
    return student_profile(student)


# ---------- Admin: manage own students ----------

@app.post("/api/admin/students")
def add_student(data: schemas.StudentRegister, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    name, roll_no = data.name.strip(), blank_to_none(data.roll_no)
    if not name or not data.password:
        raise HTTPException(status_code=400, detail="Name and password are required")
    if roll_no and db.query(models.Student).filter(models.Student.roll_no == roll_no).first():
        raise HTTPException(status_code=400, detail="Roll number already registered")
    check_name_usable(db, name, roll_no)
    student = models.Student(
        admin_id=admin.id,
        roll_no=roll_no,
        name=name,
        mobile_no=blank_to_none(data.mobile_no),
        room_no=blank_to_none(data.room_no),
        **new_student_password(data.password),
    )
    db.add(student)
    db.commit()
    return {"message": "Added successfully"}


@app.get("/api/admin/students", response_model=list[schemas.StudentOut])
def list_students(q: str | None = None, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    query = db.query(models.Student).filter(models.Student.admin_id == admin.id)
    if q:
        like = f"%{q}%"
        query = query.filter((models.Student.roll_no.like(like)) | (models.Student.name.like(like)))
    return query.order_by(models.Student.roll_no).all()


@app.put("/api/admin/students/{student_id}", response_model=schemas.StudentOut)
def update_student(student_id: int, data: schemas.StudentUpdate, db: Session = Depends(get_db),
                    admin: models.Admin = Depends(get_current_admin)):
    student = db.query(models.Student).filter(models.Student.id == student_id, models.Student.admin_id == admin.id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    if name.lower() != student.name.lower():
        check_name_usable(db, name, student.roll_no, exclude_id=student.id)
    student.name = name
    student.mobile_no = blank_to_none(data.mobile_no)
    student.room_no = blank_to_none(data.room_no)
    db.commit()
    db.refresh(student)
    return student


@app.delete("/api/admin/students/{student_id}")
def delete_student(student_id: int, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    student = db.query(models.Student).filter(models.Student.id == student_id, models.Student.admin_id == admin.id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    db.delete(student)
    db.commit()
    return {"message": "Removed"}


# ---------- Admin: own sessions & QR ----------

@app.post("/api/admin/sessions")
def create_session(data: schemas.SessionCreate, request: Request, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = models.CheckSession(admin_id=admin.id, label=data.label, date=data.date)
    db.add(session)
    db.commit()
    db.refresh(session)
    storage.save(qr_name(session), make_qr(session, request))

    return {
        "id": session.id,
        "label": session.label,
        "qr_token": session.qr_token,
        "qr_image_url": f"/api/qr/{session.id}.png",
    }


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # nothing is actually sent
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def qr_name(session: models.CheckSession) -> str:
    return f"session-{session.id}-{session.qr_token}.png"


def make_qr(session: models.CheckSession, request: Request) -> bytes:
    # Encoding a full link (not just the bare token) means a student's stock camera app or Google Lens
    # can open it directly — no in-app camera call, so the HTTPS-only getUserMedia restriction never applies.
    base = str(request.base_url).rstrip("/")
    if request.url.hostname in ("localhost", "127.0.0.1"):
        base = f"{request.url.scheme}://{lan_ip()}:{request.url.port or 80}"
    if ON_VERCEL:
        base = f"https://{request.headers['host']}"
    buf = io.BytesIO()
    qrcode.make(f"{base}/scan?token={session.qr_token}").save(buf, format="PNG")
    return buf.getvalue()


@app.get("/api/qr/{session_id}.png")
def get_qr_image(session_id: int, request: Request, db: Session = Depends(get_db),
                 admin: models.Admin = Depends(get_current_admin)):
    # Signed-in admins only: otherwise anyone could fetch a QR by guessing its number and check in from anywhere.
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session or (not admin.is_master and session.admin_id != admin.id):
        raise HTTPException(status_code=404, detail="Session not found")
    png = storage.load(qr_name(session))
    if png is None:  # older session, or no bucket configured
        png = make_qr(session, request)
        storage.save(qr_name(session), png)
    return Response(content=png, media_type="image/png")


@app.get("/api/admin/sessions")
def list_sessions(status: str | None = None, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    query = db.query(models.CheckSession).filter(models.CheckSession.admin_id == admin.id)
    if status:
        query = query.filter(models.CheckSession.status == status)
    sessions = query.order_by(models.CheckSession.created_at.desc()).all()
    return [
        {
            "id": s.id, "label": s.label, "date": s.date,
            "status": s.status, "entry_count": len(s.scans),
        }
        for s in sessions
    ]


def get_owned_session(session_id: int, admin: models.Admin, db: Session) -> models.CheckSession:
    session = db.query(models.CheckSession).filter(
        models.CheckSession.id == session_id, models.CheckSession.admin_id == admin.id
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.post("/api/admin/sessions/{session_id}/close")
def close_session(session_id: int, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = get_owned_session(session_id, admin, db)
    session.status = "closed"
    db.commit()
    return {"message": "Session closed"}


@app.delete("/api/admin/sessions/{session_id}")
def delete_session(session_id: int, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = get_owned_session(session_id, admin, db)
    name = qr_name(session)
    db.delete(session)
    db.commit()
    storage.delete(name)
    return {"message": "Removed"}


def build_logs(session: models.CheckSession) -> list[schemas.LogEntry]:
    return [
        schemas.LogEntry(
            name=log.student.name, roll_no=log.student.roll_no, mobile_no=log.student.mobile_no,
            room_no=log.student.room_no, timestamp=log.timestamp, status=log.status,
            entry_type=log.entry_type,
        )
        for log in sorted(session.scans, key=lambda l: l.timestamp, reverse=True)
    ]


def build_csv(session: models.CheckSession) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Roll Number", "Mobile No.", "Room No.", "Time (IST)", "Type"])
    for log in sorted(session.scans, key=lambda l: l.timestamp):
        writer.writerow([
            log.student.name, log.student.roll_no, log.student.mobile_no,
            log.student.room_no, log.timestamp.replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"), (log.entry_type or "").upper(),
        ])
    buffer.seek(0)
    return buffer.getvalue()


@app.get("/api/admin/sessions/{session_id}/logs", response_model=list[schemas.LogEntry])
def get_logs(session_id: int, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = get_owned_session(session_id, admin, db)
    return build_logs(session)


@app.get("/api/admin/sessions/{session_id}/export")
def export_csv(session_id: int, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = get_owned_session(session_id, admin, db)
    filename = f"{session.label.replace(' ', '_')}.csv"
    return StreamingResponse(
        iter([build_csv(session)]), media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------- Master admin: manage admins, view everything ----------

@app.post("/api/master/admins")
def create_admin(data: schemas.AdminCreate, db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    existing = db.query(models.Admin).filter(models.Admin.username == data.username).first()
    if existing:
        raise HTTPException(status_code=400, detail="Username already taken")
    new_admin = models.Admin(
        username=data.username, name=data.name, is_master=False,
        password_hash=hash_password(data.password, data.username),
    )
    db.add(new_admin)
    db.commit()
    return {"message": "Admin created"}


@app.get("/api/master/admins", response_model=list[schemas.AdminOut])
def list_admins(db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    return db.query(models.Admin).order_by(models.Admin.username).all()


@app.get("/api/master/students")
def all_students(db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    students = db.query(models.Student).order_by(models.Student.roll_no).all()
    return [
        {
            "id": s.id, "roll_no": s.roll_no, "name": s.name, "mobile_no": s.mobile_no,
            "room_no": s.room_no, "state": s.state, "admin_name": s.admin.name if s.admin else None,
        }
        for s in students
    ]


@app.get("/api/master/sessions")
def all_sessions(db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    sessions = db.query(models.CheckSession).order_by(models.CheckSession.created_at.desc()).all()
    return [
        {
            "id": s.id, "label": s.label, "date": s.date, "status": s.status,
            "entry_count": len(s.scans), "admin_name": s.admin.name if s.admin else None,
        }
        for s in sessions
    ]


@app.get("/api/master/sessions/{session_id}/logs", response_model=list[schemas.LogEntry])
def master_get_logs(session_id: int, db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return build_logs(session)


@app.get("/api/master/sessions/{session_id}/export")
def master_export_csv(session_id: int, db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    filename = f"{session.label.replace(' ', '_')}.csv"
    return StreamingResponse(
        iter([build_csv(session)]), media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------- Scan endpoint (the core of the system, public — students authenticate inline) ----------

@app.post("/api/scan", response_model=schemas.ScanResponse)
def scan(data: schemas.ScanRequest, db: Session = Depends(get_db)):
    student = find_student(db, data.roll_no, data.password)
    if not student:
        return schemas.ScanResponse(status="invalid", message="Login details incorrect")

    session = db.query(models.CheckSession).filter(models.CheckSession.qr_token == data.qr_token).first()
    if not session:
        return schemas.ScanResponse(status="invalid", message="QR code not recognized")
    if session.admin_id != student.admin_id:
        return schemas.ScanResponse(status="invalid", message="This code isn't for your hostel")
    if session.status != "active":
        return schemas.ScanResponse(status="invalid", message="This session is closed")

    # Flip the student's state. The conditions make this safe if two requests arrive together.
    now = datetime.utcnow()
    new_state = "out" if student.state == "in" else "in"
    changed = db.query(models.Student).filter(
        models.Student.id == student.id,
        models.Student.state == student.state,
        or_(models.Student.last_scan_at.is_(None),
            models.Student.last_scan_at <= now - timedelta(seconds=SCAN_COOLDOWN_SECONDS)),
    ).update({"state": new_state, "last_scan_at": now}, synchronize_session=False)

    if not changed:
        db.rollback()
        db.refresh(student)
        return schemas.ScanResponse(
            status="duplicate",
            message=f"Already marked {student.state.upper()}. Wait {SCAN_COOLDOWN_SECONDS} seconds to scan again.",
            name=student.name, entry_type=student.state, timestamp=student.last_scan_at,
        )

    db.add(models.ScanLog(student_id=student.id, session_id=session.id, status="success",
                          entry_type=new_state, timestamp=now))
    db.commit()
    return schemas.ScanResponse(
        status="success", message=f"Marked {new_state.upper()}: {session.label}",
        name=student.name, entry_type=new_state, timestamp=now,
    )


@app.get("/")
def root():
    return {"status": "Hostel check-in API running"}
