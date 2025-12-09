from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from pydantic import BaseModel
import pandas as pd

# ===========================
# 🔐 تنظیمات
# ===========================
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "123"

SQLALCHEMY_DATABASE_URL = "sqlite:///./uni_system_final.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ===========================
# 📝 مدل‌های دیتابیس
# ===========================
class Booking(Base):
    __tablename__ = "bookings"
    id = Column(Integer, primary_key=True, index=True)
    user_name = Column(String)      
    info_id = Column(String)        
    resource_name = Column(String)
    day_name = Column(String)
    hour = Column(Integer)
    booking_type = Column(String)

class Resource(Base):
    __tablename__ = "resources"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True)

class Day(Base):
    __tablename__ = "days"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True)
    order = Column(Integer)

class Hour(Base):
    __tablename__ = "hours"
    id = Column(Integer, primary_key=True, index=True)
    value = Column(Integer, unique=True)
    label = Column(String)

Base.metadata.create_all(bind=engine)

# ===========================
# 📦 ورودی‌ها
# ===========================
class LoginRequest(BaseModel):
    username: str
    password: str

class BookingCreate(BaseModel):
    user_name: str
    info_id: str
    resource_name: str
    day_name: str
    hour: int
    booking_type: str 

class ItemCreate(BaseModel):
    name: str

class HourCreate(BaseModel):
    value: int
    label: str

app = FastAPI(title="سیستم جامع مدیریت دانشگاه")
app.mount("/static", StaticFiles(directory="static"), name="static")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

@app.on_event("startup")
def startup_event():
    db = SessionLocal()
    if not db.query(Day).first():
        days = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه"]
        for i, d in enumerate(days): db.add(Day(name=d, order=i))
    if not db.query(Resource).first():
        db.add(Resource(name="کلاس ۱۰۱"))
    if not db.query(Hour).first():
        for h in range(8, 18): db.add(Hour(value=h, label=f"{h}:00 تا {h+1}:00"))
    db.commit()
    db.close()

# ===========================
# 🔑 لاگین
# ===========================
@app.post("/api/login")
def login(creds: LoginRequest):
    if creds.username == ADMIN_USERNAME and creds.password == ADMIN_PASSWORD:
        return {"msg": "OK"}
    raise HTTPException(401, "نام کاربری یا رمز عبور اشتباه است")

# ===========================
# 📅 جدول و اکسل
# ===========================
@app.get("/api/schedule-grid")
def get_grid(type_filter: str = Query("student"), db: Session = Depends(get_db)):
    bookings = db.query(Booking).filter(Booking.booking_type == type_filter).all()
    db_days = db.query(Day).order_by(Day.order).all()
    db_hours = db.query(Hour).order_by(Hour.value).all()
    days_names = [d.name for d in db_days]
    grid_data = []

    for h in db_hours:
        row = {"hour_label": h.label}
        for day in days_names:
            row[day] = "---"
            found = next((b for b in bookings if b.day_name == day and b.hour == h.value), None)
            if found:
                row[day] = {"id": found.id, "user": found.user_name, "info": found.info_id, "res": found.resource_name}
        grid_data.append(row)
    return {"columns": ["ساعت"] + days_names, "rows": grid_data}

@app.get("/api/export-excel")
def export_excel(type_filter: str = Query("student"), db: Session = Depends(get_db)):
    bookings = db.query(Booking).filter(Booking.booking_type == type_filter).all()
    db_days = [d.name for d in db.query(Day).order_by(Day.order).all()]
    db_hours = db.query(Hour).order_by(Hour.value).all()
    hour_values = [h.value for h in db_hours]
    hour_labels = [h.label for h in db_hours]
    
    data = {day: ["---"] * len(db_hours) for day in db_days}
    data["ساعت"] = hour_labels
    
    for b in bookings:
        if b.day_name in db_days and b.hour in hour_values:
            idx = hour_values.index(b.hour)
            data[b.day_name][idx] = f"{b.user_name}\n({b.info_id})\n{b.resource_name}"

    df = pd.DataFrame(data)
    cols = ["ساعت"] + db_days
    df = df[cols]
    filename = f"schedule_{type_filter}.xlsx"
    df.to_excel(filename, index=False)
    return FileResponse(path=filename, filename=filename)

# ===========================
# 📝 ثبت رزرو با اعتبارسنجی
# ===========================
@app.post("/api/book")
def create_booking(booking: BookingCreate, db: Session = Depends(get_db)):
    # 1. اعتبارسنجی: آیا فیلدها خالی هستند؟
    if not booking.user_name.strip() or not booking.info_id.strip():
        raise HTTPException(status_code=400, detail="نام و مشخصات نمی‌تواند خالی باشد!")

    # 2. بررسی تداخل
    existing = db.query(Booking).filter(
        Booking.resource_name == booking.resource_name,
        Booking.day_name == booking.day_name,
        Booking.hour == booking.hour
    ).first()
    if existing:
        raise HTTPException(409, detail=f"تداخل! رزرو شده توسط: {existing.user_name}")

    new_b = Booking(**booking.dict())
    db.add(new_b)
    db.commit()
    return {"msg": "OK"}

@app.delete("/api/book/{book_id}")
def delete_booking(book_id: int, db: Session = Depends(get_db)):
    db.query(Booking).filter(Booking.id == book_id).delete()
    db.commit()
    return {"msg": "Deleted"}

# ===========================
# ⚙️ مدیریت منابع با اعتبارسنجی
# ===========================
@app.get("/api/resources")
def get_res(db: Session = Depends(get_db)): return db.query(Resource).all()

@app.post("/api/resources")
def add_res(item: ItemCreate, db: Session = Depends(get_db)):
    if not item.name.strip(): raise HTTPException(400, detail="نام اتاق نمی‌تواند خالی باشد")
    db.add(Resource(name=item.name)); db.commit(); return {"msg":"ok"}

@app.delete("/api/resources/{name}")
def del_res(name: str, db: Session = Depends(get_db)): db.query(Resource).filter(Resource.name==name).delete(); db.commit(); return {"msg":"ok"}

@app.get("/api/days")
def get_days(db: Session = Depends(get_db)): return db.query(Day).order_by(Day.order).all()

@app.post("/api/days")
def add_day(item: ItemCreate, db: Session = Depends(get_db)): 
    if not item.name.strip(): raise HTTPException(400, detail="نام روز نمی‌تواند خالی باشد")
    c = db.query(Day).count()
    db.add(Day(name=item.name, order=c)); db.commit(); return {"msg":"ok"}

@app.delete("/api/days/{name}")
def del_day(name: str, db: Session = Depends(get_db)): db.query(Day).filter(Day.name==name).delete(); db.commit(); return {"msg":"ok"}

@app.get("/api/hours")
def get_hours(db: Session = Depends(get_db)): return db.query(Hour).order_by(Hour.value).all()

@app.post("/api/hours")
def add_hour(item: HourCreate, db: Session = Depends(get_db)):
    if not item.label.strip(): raise HTTPException(400, detail="عنوان ساعت نمی‌تواند خالی باشد")
    db.add(Hour(value=item.value, label=item.label)); db.commit(); return {"msg":"ok"}

@app.delete("/api/hours/{val}")
def del_hour(val: int, db: Session = Depends(get_db)): db.query(Hour).filter(Hour.value==val).delete(); db.commit(); return {"msg":"ok"}