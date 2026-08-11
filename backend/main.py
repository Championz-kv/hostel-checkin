import os
import io
import csv
import uuid
import hashlib
from fastapi import FastAPI, Depends, HTTPException, Header, Request
from fastapi.responses import StreamingResponse, FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
import qrcode

from database import Base, engine, get_db, SessionLocal
import models
import schemas

Base.metadata.create_all(bind=engine)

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


def seed_demo_data():
    db = SessionLocal()
    try:
        if db.query(models.Admin).count() == 0:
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
                                room_no="A-101", password_hash=hash_password("test123", "CS101")),
                models.Student(admin_id=demo.id, roll_no="CS102", name="Priya Nair", mobile_no="9876500002",
                                room_no="A-102", password_hash=hash_password("test123", "CS102")),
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
    student = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if not student or student.password_hash != hash_password(data.password, data.roll_no):
        raise HTTPException(status_code=401, detail="Invalid roll number or password")
    return {
        "name": student.name,
        "roll_no": student.roll_no,
        "mobile_no": student.mobile_no,
        "room_no": student.room_no,
    }


# ---------- Admin: manage own students ----------

@app.post("/api/admin/students")
def add_student(data: schemas.StudentRegister, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    existing = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if existing:
        raise HTTPException(status_code=400, detail="Roll number already registered")
    student = models.Student(
        admin_id=admin.id,
        roll_no=data.roll_no,
        name=data.name,
        mobile_no=data.mobile_no,
        room_no=data.room_no,
        password_hash=hash_password(data.password, data.roll_no),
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
    student.name = data.name
    student.mobile_no = data.mobile_no
    student.room_no = data.room_no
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
def create_session(data: schemas.SessionCreate, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    session = models.CheckSession(admin_id=admin.id, label=data.label, session_type=data.session_type, date=data.date)
    db.add(session)
    db.commit()
    db.refresh(session)

    return {
        "id": session.id,
        "label": session.label,
        "qr_token": session.qr_token,
        "qr_image_url": f"/api/qr/{session.id}.png",
    }


@app.get("/api/qr/{session_id}.png")
def get_qr_image(session_id: int, request: Request, db: Session = Depends(get_db)):
    # Generated on the fly (not saved to disk) so it survives restarts on hosts without persistent storage.
    session = db.query(models.CheckSession).filter(models.CheckSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    # Encoding a full link (not just the bare token) means a student's stock camera app or Google Lens
    # can open it directly — no in-app camera call, so the HTTPS-only getUserMedia restriction never applies.
    base = str(request.base_url).rstrip("/")
    scan_link = f"{base}/scan?token={session.qr_token}"
    img = qrcode.make(scan_link)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.get("/api/admin/sessions")
def list_sessions(status: str | None = None, db: Session = Depends(get_db), admin: models.Admin = Depends(get_current_admin)):
    query = db.query(models.CheckSession).filter(models.CheckSession.admin_id == admin.id)
    if status:
        query = query.filter(models.CheckSession.status == status)
    sessions = query.order_by(models.CheckSession.created_at.desc()).all()
    return [
        {
            "id": s.id, "label": s.label, "type": s.session_type, "date": s.date,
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


def build_logs(session: models.CheckSession) -> list[schemas.LogEntry]:
    return [
        schemas.LogEntry(
            name=log.student.name, roll_no=log.student.roll_no, mobile_no=log.student.mobile_no,
            room_no=log.student.room_no, timestamp=log.timestamp, status=log.status,
        )
        for log in sorted(session.scans, key=lambda l: l.timestamp, reverse=True)
    ]


def build_csv(session: models.CheckSession) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Roll Number", "Mobile No.", "Room No.", "Time", "Status"])
    for log in sorted(session.scans, key=lambda l: l.timestamp):
        writer.writerow([
            log.student.name, log.student.roll_no, log.student.mobile_no,
            log.student.room_no, log.timestamp.strftime("%Y-%m-%d %H:%M:%S"), log.status,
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
            "room_no": s.room_no, "admin_name": s.admin.name if s.admin else None,
        }
        for s in students
    ]


@app.get("/api/master/sessions")
def all_sessions(db: Session = Depends(get_db), _master: models.Admin = Depends(get_current_master)):
    sessions = db.query(models.CheckSession).order_by(models.CheckSession.created_at.desc()).all()
    return [
        {
            "id": s.id, "label": s.label, "type": s.session_type, "date": s.date, "status": s.status,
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
    student = db.query(models.Student).filter(models.Student.roll_no == data.roll_no).first()
    if not student or student.password_hash != hash_password(data.password, data.roll_no):
        return schemas.ScanResponse(status="invalid", message="Login details incorrect")

    session = db.query(models.CheckSession).filter(models.CheckSession.qr_token == data.qr_token).first()
    if not session:
        return schemas.ScanResponse(status="invalid", message="QR code not recognized")
    if session.admin_id != student.admin_id:
        return schemas.ScanResponse(status="invalid", message="This code isn't for your hostel")
    if session.status != "active":
        return schemas.ScanResponse(status="invalid", message="This session is closed")

    existing = (
        db.query(models.ScanLog)
        .filter(models.ScanLog.student_id == student.id, models.ScanLog.session_id == session.id)
        .first()
    )
    if existing:
        return schemas.ScanResponse(
            status="duplicate", message="You're already marked for this session",
            name=student.name, timestamp=existing.timestamp,
        )

    log = models.ScanLog(student_id=student.id, session_id=session.id, status="success")
    db.add(log)
    try:
        db.commit()
        db.refresh(log)
    except IntegrityError:
        db.rollback()
        return schemas.ScanResponse(status="duplicate", message="Already marked for this session", name=student.name)

    return schemas.ScanResponse(status="success", message=f"Marked {session.label}", name=student.name, timestamp=log.timestamp)


@app.get("/")
def root():
    return {"status": "Hostel check-in API running"}