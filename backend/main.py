from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Union
from sqlalchemy import create_engine, Column, Integer, String, ForeignKey, Table, DateTime
from sqlalchemy import Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, relationship
from datetime import datetime, timedelta
from passlib.context import CryptContext
import asyncio
import os
import smtplib
from email.message import EmailMessage

DATABASE_URL = "sqlite:///./users.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)

class Veterinaria(Base):
    __tablename__ = "veterinarias"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, index=True)
    direccion = Column(String)
    telefono = Column(String)
    correo = Column(String, unique=True, index=True)

class Cliente(Base):
    __tablename__ = "clientes"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, index=True)
    direccion = Column(String)
    telefono = Column(String)
    correo = Column(String, unique=True, index=True)
    mascotas = relationship("Mascota", back_populates="cliente")

class Mascota(Base):
    __tablename__ = "mascotas"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, index=True)
    especie = Column(String)
    raza = Column(String)
    edad = Column(Integer)
    cliente_id = Column(Integer, ForeignKey('clientes.id'))
    cliente = relationship("Cliente", back_populates="mascotas")

class Cita(Base):
    __tablename__ = 'citas'
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey('clientes.id'))
    motivo = Column(String)
    fecha = Column(DateTime)
    estado = Column(String, default='Pendiente')
    reminder_sent = Column(Boolean, default=False)

# association table for citas <-> mascotas (many-to-many)
cita_mascota = Table(
    'cita_mascota', Base.metadata,
    Column('cita_id', Integer, ForeignKey('citas.id')),
    Column('mascota_id', Integer, ForeignKey('mascotas.id'))
)

# relationship between Cita and Mascota (many-to-many)
Cita.mascotas = relationship('Mascota', secondary=cita_mascota)

class UserCreate(BaseModel):
    username: str
    password: str

class VeterinariaCreate(BaseModel):
    nombre: str
    direccion: str
    telefono: str
    correo: str

class VeterinariaResponse(BaseModel):
    id: int
    nombre: str
    direccion: str
    telefono: str
    correo: str

class ClienteCreate(BaseModel):
    nombre: str
    direccion: str
    telefono: str
    correo: str

class ClienteResponse(BaseModel):
    id: int
    nombre: str
    direccion: str
    telefono: str
    correo: str

class MascotaCreate(BaseModel):
    nombre: str
    especie: str
    raza: str
    edad: int
    cliente_id: int

class MascotaResponse(BaseModel):
    id: int
    nombre: str
    especie: str
    raza: str
    edad: int
    cliente_id: int

class CitaCreate(BaseModel):
    cliente_id: int
    motivo: str
    fecha: Union[str, int]
    mascota_ids: list[int]

class CitaResponse(BaseModel):
    id: int
    cliente_id: int
    motivo: str
    fecha: int  # epoch ms
    mascota_ids: list[int]


class CitaResponseExtended(CitaResponse):
    estado: str
    reminder_sent: bool

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def create_default_user(db: Session):
    user = db.query(User).filter(User.username == "admin").first()
    if not user:
        hashed_password = pwd_context.hash("admin")
        user = User(username="admin", hashed_password=hashed_password)
        db.add(user)
        db.commit()
    else:
        # if existing admin hash isn't compatible with current scheme or
        # doesn't verify against the default password, reset to default
        try:
            valid = pwd_context.verify("admin", user.hashed_password)
        except Exception:
            valid = False
        if not valid:
            user.hashed_password = pwd_context.hash("admin")
            db.add(user)
            db.commit()

@app.on_event("startup")
async def startup():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    create_default_user(db)
    db.close()
    try:
        asyncio.create_task(reminder_loop())
    except Exception:
        pass

@app.post("/login")
def login(user: UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.username == user.username).first()
    if not db_user or not pwd_context.verify(user.password, db_user.hashed_password):
        raise HTTPException(status_code=401, detail="Credenciales incorrectas")
    return {"message": "Login exitoso"}

@app.post("/veterinarias", response_model=VeterinariaResponse)
def registrar_veterinaria(veterinaria: VeterinariaCreate, db: Session = Depends(get_db)):
    db_veterinaria = db.query(Veterinaria).filter(Veterinaria.correo == veterinaria.correo).first()
    if db_veterinaria:
        raise HTTPException(status_code=400, detail="El correo ya está registrado")
    
    nueva_veterinaria = Veterinaria(
        nombre=veterinaria.nombre,
        direccion=veterinaria.direccion,
        telefono=veterinaria.telefono,
        correo=veterinaria.correo
    )
    db.add(nueva_veterinaria)
    db.commit()
    db.refresh(nueva_veterinaria)
    return nueva_veterinaria

@app.get("/veterinarias", response_model=list[VeterinariaResponse])
def obtener_veterinarias(db: Session = Depends(get_db)):
    return db.query(Veterinaria).all()

@app.get("/veterinarias/{veterinaria_id}", response_model=VeterinariaResponse)
def obtener_veterinaria(veterinaria_id: int, db: Session = Depends(get_db)):
    veterinaria = db.query(Veterinaria).filter(Veterinaria.id == veterinaria_id).first()
    if not veterinaria:
        raise HTTPException(status_code=404, detail="Veterinaria no encontrada")
    return veterinaria

# CRUD Clientes
@app.post("/clientes", response_model=ClienteResponse)
def crear_cliente(cliente: ClienteCreate, db: Session = Depends(get_db)):
    existing = db.query(Cliente).filter(Cliente.correo == cliente.correo).first()
    if existing:
        raise HTTPException(status_code=400, detail="El correo del cliente ya está registrado")
    c = Cliente(nombre=cliente.nombre, direccion=cliente.direccion, telefono=cliente.telefono, correo=cliente.correo)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c

@app.get("/clientes", response_model=list[ClienteResponse])
def listar_clientes(db: Session = Depends(get_db)):
    return db.query(Cliente).all()

@app.get("/clientes/{cliente_id}", response_model=ClienteResponse)
def obtener_cliente(cliente_id: int, db: Session = Depends(get_db)):
    c = db.query(Cliente).filter(Cliente.id == cliente_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return c

@app.put("/clientes/{cliente_id}", response_model=ClienteResponse)
def actualizar_cliente(cliente_id: int, cliente: ClienteCreate, db: Session = Depends(get_db)):
    c = db.query(Cliente).filter(Cliente.id == cliente_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    c.nombre = cliente.nombre
    c.direccion = cliente.direccion
    c.telefono = cliente.telefono
    c.correo = cliente.correo
    db.commit()
    db.refresh(c)
    return c

@app.delete("/clientes/{cliente_id}")
def eliminar_cliente(cliente_id: int, db: Session = Depends(get_db)):
    c = db.query(Cliente).filter(Cliente.id == cliente_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    db.delete(c)
    db.commit()
    return {"detail": "Cliente eliminado"}

# CRUD Mascotas
@app.post("/mascotas", response_model=MascotaResponse)
def crear_mascota(m: MascotaCreate, db: Session = Depends(get_db)):
    cliente = db.query(Cliente).filter(Cliente.id == m.cliente_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    mascota = Mascota(nombre=m.nombre, especie=m.especie, raza=m.raza, edad=m.edad, cliente_id=m.cliente_id)
    db.add(mascota)
    db.commit()
    db.refresh(mascota)
    return mascota

@app.get("/mascotas", response_model=list[MascotaResponse])
def listar_mascotas(db: Session = Depends(get_db)):
    return db.query(Mascota).all()

@app.get("/mascotas/{mascota_id}", response_model=MascotaResponse)
def obtener_mascota(mascota_id: int, db: Session = Depends(get_db)):
    m = db.query(Mascota).filter(Mascota.id == mascota_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Mascota no encontrada")
    return m

@app.put("/mascotas/{mascota_id}", response_model=MascotaResponse)
def actualizar_mascota(mascota_id: int, m: MascotaCreate, db: Session = Depends(get_db)):
    mascota = db.query(Mascota).filter(Mascota.id == mascota_id).first()
    if not mascota:
        raise HTTPException(status_code=404, detail="Mascota no encontrada")
    mascota.nombre = m.nombre
    mascota.especie = m.especie
    mascota.raza = m.raza
    mascota.edad = m.edad
    mascota.cliente_id = m.cliente_id
    db.commit()
    db.refresh(mascota)
    return mascota

@app.delete("/mascotas/{mascota_id}")
def eliminar_mascota(mascota_id: int, db: Session = Depends(get_db)):
    m = db.query(Mascota).filter(Mascota.id == mascota_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Mascota no encontrada")
    db.delete(m)
    db.commit()
    return {"detail": "Mascota eliminada"}


# CRUD Citas
@app.post("/citas", response_model=CitaResponseExtended)
def crear_cita(cita: CitaCreate, db: Session = Depends(get_db)):
    # validate cliente exists
    cliente = db.query(Cliente).filter(Cliente.id == cita.cliente_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    # parse fecha: accept epoch ms (int) or ISO string
    fecha_dt = None
    if isinstance(cita.fecha, (int, float)) or (isinstance(cita.fecha, str) and cita.fecha.isdigit()):
        ms = int(cita.fecha)
        fecha_dt = datetime.fromtimestamp(ms / 1000)
    else:
        # support ISO with 'Z' by replacing Z with +00:00
        try:
            s = str(cita.fecha)
            if s.endswith('Z'):
                s = s[:-1] + '+00:00'
            fecha_dt = datetime.fromisoformat(s)
        except Exception:
            raise HTTPException(status_code=400, detail="Formato de fecha inválido, use epoch ms o ISO 8601")

    nueva = Cita(cliente_id=cita.cliente_id, motivo=cita.motivo, fecha=fecha_dt, estado='Pendiente', reminder_sent=False)
    # attach mascotas
    mascotas_objs = []
    for mid in cita.mascota_ids:
        m = db.query(Mascota).filter(Mascota.id == mid).first()
        if not m:
            raise HTTPException(status_code=404, detail=f"Mascota {mid} no encontrada")
        if m.cliente_id != cita.cliente_id:
            raise HTTPException(status_code=400, detail=f"Mascota {mid} no pertenece al cliente {cita.cliente_id}")
        mascotas_objs.append(m)

    db.add(nueva)
    db.commit()
    # refresh and associate
    db.refresh(nueva)
    for m in mascotas_objs:
        nueva.mascotas.append(m)
    db.commit()
    db.refresh(nueva)

    # return fecha as epoch ms to avoid timezone parsing issues on frontend
    ts = int(nueva.fecha.timestamp() * 1000)
    return CitaResponseExtended(
        id=nueva.id,
        cliente_id=nueva.cliente_id,
        motivo=nueva.motivo,
        fecha=ts,
        mascota_ids=[m.id for m in nueva.mascotas],
        estado=nueva.estado,
        reminder_sent=nueva.reminder_sent,
    )


@app.get('/citas', response_model=list[CitaResponseExtended])
def listar_citas(db: Session = Depends(get_db)):
    citas = db.query(Cita).all()
    out = []
    for c in citas:
        out.append(CitaResponseExtended(id=c.id, cliente_id=c.cliente_id, motivo=c.motivo, fecha=int(c.fecha.timestamp()*1000), mascota_ids=[m.id for m in c.mascotas], estado=c.estado, reminder_sent=bool(c.reminder_sent)))
    return out


@app.get('/citas/{cita_id}', response_model=CitaResponseExtended)
def obtener_cita(cita_id: int, db: Session = Depends(get_db)):
    c = db.query(Cita).filter(Cita.id == cita_id).first()
    if not c:
        raise HTTPException(status_code=404, detail='Cita no encontrada')
    return CitaResponseExtended(id=c.id, cliente_id=c.cliente_id, motivo=c.motivo, fecha=int(c.fecha.timestamp()*1000), mascota_ids=[m.id for m in c.mascotas], estado=c.estado, reminder_sent=bool(c.reminder_sent))


@app.delete('/citas/{cita_id}')
def eliminar_cita(cita_id: int, db: Session = Depends(get_db)):
    c = db.query(Cita).filter(Cita.id == cita_id).first()
    if not c:
        raise HTTPException(status_code=404, detail='Cita no encontrada')
    db.delete(c)
    db.commit()
    return {'detail': 'Cita eliminada'}


@app.put('/citas/{cita_id}/confirm')
def confirmar_cita(cita_id: int, db: Session = Depends(get_db)):
    c = db.query(Cita).filter(Cita.id == cita_id).first()
    if not c:
        raise HTTPException(status_code=404, detail='Cita no encontrada')
    c.estado = 'Confirmada'
    db.add(c)
    db.commit()
    db.refresh(c)
    return {'detail': 'Cita confirmada', 'id': c.id, 'estado': c.estado}


@app.post('/email/test')
def send_test_email_endpoint(payload: dict):
    to = payload.get('to')
    subject = payload.get('subject', 'Prueba de correo')
    body = payload.get('body', 'Este es un correo de prueba desde la aplicación.')
    if not to:
        raise HTTPException(status_code=400, detail='Falta campo "to"')
    ok = send_email_sync(to, subject, body)
    if ok:
        return {'detail': 'Email enviado'}
    raise HTTPException(status_code=500, detail='No se pudo enviar el email; revisa la configuración SMTP y los logs')


def send_email_sync(to_email: str, subject: str, body: str) -> bool:
    smtp_host = os.getenv('SMTP_HOST')
    smtp_port = os.getenv('SMTP_PORT')
    smtp_user = os.getenv('SMTP_USER')
    smtp_pass = os.getenv('SMTP_PASS')
    if not smtp_host or not smtp_port:
        return False
    try:
        msg = EmailMessage()
        msg['From'] = smtp_user or f'no-reply@{smtp_host}'
        msg['To'] = to_email
        msg['Subject'] = subject
        msg.set_content(body)
        port = int(smtp_port)
        if port == 465:
            server = smtplib.SMTP_SSL(smtp_host, port)
        else:
            server = smtplib.SMTP(smtp_host, port)
            server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        print('Error sending email:', e)
        return False


async def reminder_loop():
    # runs in background; checks for confirmed citas within 24h and not yet reminded
    while True:
        try:
            db = SessionLocal()
            now = datetime.now()
            window_end = now + timedelta(hours=24)
            pendientes = db.query(Cita).filter(Cita.estado == 'Confirmada', Cita.reminder_sent == False, Cita.fecha >= now, Cita.fecha <= window_end).all()
            for cita in pendientes:
                # lookup cliente email
                cliente = db.query(Cliente).filter(Cliente.id == cita.cliente_id).first()
                body = f'Recordatorio: Tiene una cita programada el {cita.fecha.isoformat()} para motivo: {cita.motivo}.'
                sent = False
                if cliente and cliente.correo:
                    # try sending email in a thread to avoid blocking
                    sent = await asyncio.to_thread(send_email_sync, cliente.correo, 'Recordatorio de cita', body)
                if not sent:
                    # fallback: log to console
                    print('Reminder (log) for cita', cita.id, 'cliente', cita.cliente_id, 'fecha', cita.fecha)
                # mark reminder sent to avoid duplicates
                cita.reminder_sent = True
                db.add(cita)
                db.commit()
            db.close()
        except Exception as e:
            print('Error in reminder loop:', e)
        await asyncio.sleep(60)
