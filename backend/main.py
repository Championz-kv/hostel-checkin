import os
import io
import csv
import hashlib
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
import qrcode

from database import Base, engine, get_db
import models
import schemas

Base.metadata.create_all(bind=engine)


def seed_dummy_students():
    from database import SessionLocal
    db = SessionLocal()
    try:
        if db.query(models.Student).count() == 0:
            dummies = [
                models.Student(roll_no="CS101", name="Aarav Sharma", mobile_no="9876500001",
                                room_no="A-101", password_hash=hash_password("test123", "CS101")),
                models.Student(roll_no="CS102", name="Priya Nair", mobile_no="9876500002",
                                room_no="A-102", password_hash=hash_password("test123", "CS102")),
            ]
            db.add_all(dummies)
            db.commit()
    finally:
        db.close()

ADMIN_KEY = os.environ.get("ADMIN_KEY", "changeme123")  # set a real one via env var
QR_DIR = os.path.join(os.path.dirname(__file__), "static", "qr")
os.makedirs(QR_DIR, exist_ok=True)

app = FastAPI(title="Hostel Check-in System")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten this to your actual frontend domain in production
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")


@app.get("/scan")
def serve_student_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "student.html"))


@app.get("/admin")
def serve_admin_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "admin.html"))


def hash_password(password: str, roll_no: str) -> str:
    # Simple salted hash for the prototype. Swap for passlib/bcrypt before real deployment.
    return hashlib.sha256(f"{roll_no}:{password}".encode()).hexdigest()


seed_dummy_students()


def check_admin(x_admin_key: str | None = Header(default=None), admin_key: str | None = None):
    # Accepts the key via header (used by fetch calls) or query param (needed for direct-download links).
    key = x_admin_key or admin_key
    if key != ADMIN_KEY:
        raise HTTPException(status_code=403, detail="Invalid admin key")


# ---------- Student registration & login ----------

@app.post("/api/students/register")
def register_student(data: schemas.StudentRegister, db: Session = Depends(get_db)):
    existing = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if existing:
        raise HTTPException(status_code=400, detail="Roll number already registered")
    student = models.Student(
        roll_no=data.roll_no,
        name=data.name,
        mobile_no=data.mobile_no,
        room_no=data.room_no,
        password_hash=hash_password(data.password, data.roll_no),
    )
    db.add(student)
    db.commit()
    return {"message": "Registered successfully"}


@app.post("/api/students/login")
def login_student(data: schemas.StudentLogin, db: Session = Depends(get_db)):
    student = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if not student or student.password_hash != hash_password(data.password, data.roll_no):
        raise HTTPException(status_code=401, detail="Invalid roll number or password")
    return {
        "name": student.name,
        "roll_no": student.roll_no,
        "mobile_no": student.mobile_no,
        "room_no": student.room_no,
    }


# ---------- Admin: manage students ----------

@app.get("/api/admin/students", response_model=list[schemas.StudentOut])
def list_students(q: str | None = None, db: Session = Depends(get_db), _=Depends(check_admin)):
    query = db.query(models.Student)
    if q:
        like = f"%{q}%"
        query = query.filter((models.Student.roll_no.like(like)) | (models.Student.name.like(like)))
    return query.order_by(models.Student.roll_no).all()


@app.put("/api/admin/students/{student_id}", response_model=schemas.StudentOut)
def update_student(student_id: int, data: schemas.StudentUpdate, db: Session = Depends(get_db), _=Depends(check_admin)):
    student = db.query(models.Student).filter(models.Student.id == student_id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    student.name = data.name
    student.mobile_no = data.mobile_no
    student.room_no = data.room_no
    db.commit()
    db.refresh(student)
    return student


@app.delete("/api/admin/students/{student_id}")
def delete_student(student_id: int, db: Session = Depends(get_db), _=Depends(check_admin)):
    student = db.query(models.Student).filter(models.Student.id == student_id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    db.delete(student)
    db.commit()
    return {"message": "Removed"}


# ---------- Admin: sessions & QR ----------

@app.post("/api/admin/sessions")
def create_session(data: schemas.SessionCreate, db: Session = Depends(get_db), _=Depends(check_admin)):
    session = models.CheckSession(label=data.label, session_type=data.session_type, date=data.date)
    db.add(session)
    db.commit()
    db.refresh(session)

    img = qrcode.make(session.qr_token)
    path = os.path.join(QR_DIR, f"{session.id}.png")
    img.save(path)

    return {
        "id": session.id,
        "label": session.label,
        "qr_token": session.qr_token,
        "qr_image_url": f"/static/qr/{session.id}.png",
    }


@app.get("/api/admin/sessions")
def list_sessions(db: Session = Depends(get_db), _=Depends(check_admin)):
    sessions = db.query(models.CheckSession).order_by(models.CheckSession.created_at.desc()).all()
    return [
        {
            "id": s.id, "label": s.label, "type": s.session_type, "date": s.date,
            "status": s.status, "entry_count": len(s.scans),
        }
        for s in sessions
    ]


@app.post("/api/admin/sessions/{session_id}/close")
def close_session(session_id: int, db: Session = Depends(get_db), _=Depends(check_admin)):
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.status = "closed"
    db.commit()
    return {"message": "Session closed"}


@app.get("/api/admin/sessions/{session_id}/logs", response_model=list[schemas.LogEntry])
def get_logs(session_id: int, db: Session = Depends(get_db), _=Depends(check_admin)):
    logs = (
        db.query(models.ScanLog)
        .filter(models.ScanLog.session_id == session_id)
        .order_by(models.ScanLog.timestamp.desc())
        .all()
    )
    result = []
    for log in logs:
        result.append(schemas.LogEntry(
            name=log.student.name,
            roll_no=log.student.roll_no,
            mobile_no=log.student.mobile_no,
            room_no=log.student.room_no,
            timestamp=log.timestamp,
            status=log.status,
        ))
    return result


@app.get("/api/admin/sessions/{session_id}/export")
def export_csv(session_id: int, db: Session = Depends(get_db), _=Depends(check_admin)):
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    logs = (
        db.query(models.ScanLog)
        .filter(models.ScanLog.session_id == session_id)
        .order_by(models.ScanLog.timestamp)
        .all()
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Roll Number", "Mobile No.", "Room No.", "Time", "Status"])
    for log in logs:
        writer.writerow([
            log.student.name,
            log.student.roll_no,
            log.student.mobile_no,
            log.student.room_no,
            log.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            log.status,
        ])
    buffer.seek(0)
    filename = f"{session.label.replace(' ', '_')}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------- Scan endpoint (the core of the system) ----------

@app.post("/api/scan", response_model=schemas.ScanResponse)
def scan(data: schemas.ScanRequest, db: Session = Depends(get_db)):
    student = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if not student or student.password_hash != hash_password(data.password, data.roll_no):
        return schemas.ScanResponse(status="invalid", message="Login details incorrect")

    session = db.query(models.CheckSession).filter(models.CheckSession.qr_token == data.qr_token).first()
    if not session:
        return schemas.ScanResponse(status="invalid", message="QR code not recognized")
    if session.status != "active":
        return schemas.ScanResponse(status="invalid", message="This session is closed")

    existing = (
        db.query(models.ScanLog)
        .filter(models.ScanLog.student_id == student.id, models.ScanLog.session_id == session.id)
        .first()
    )
    if existing:
        return schemas.ScanResponse(
            status="duplicate",
            message="You're already marked for this session",
            name=student.name,
            timestamp=existing.timestamp,
        )

    log = models.ScanLog(student_id=student.id, session_id=session.id, status="success")
    db.add(log)
    try:
        db.commit()
        db.refresh(log)
    except IntegrityError:
        # Two simultaneous scans from the same student landed at once — treat the second as duplicate.
        db.rollback()
        return schemas.ScanResponse(status="duplicate", message="Already marked for this session", name=student.name)

    return schemas.ScanResponse(
        status="success",
        message=f"Marked {session.label}",
        name=student.name,
        timestamp=log.timestamp,
    )


@app.get("/")
def root():
    return {"status": "Hostel check-in API running"}
