from datetime import datetime, timedelta, timezone
from hashlib import sha256
import secrets

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from database import obtener_db
from models import SesionUsuario, Usuario
from seguridad import crear_hash_password, verificar_password


router = APIRouter(
    prefix="/auth",
    tags=["Autenticación"],
)

bearer = HTTPBearer(auto_error=False)
DURACION_SESION_SEGUNDOS = 3600

# Permite comprobar un hash incluso si el usuario no existe.
HASH_FICTICIO = crear_hash_password(secrets.token_urlsafe(32))


def ahora_utc():
    # SQLite utiliza aquí fechas sin información de zona.
    # Todas las fechas de sesión se interpretan como UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def huella_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def error_autenticacion():
    return HTTPException(
        status_code=401,
        detail="Credenciales inválidas o sesión vencida.",
        headers={"WWW-Authenticate": "Bearer"},
    )


class LoginSolicitud(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre_usuario: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class LoginRespuesta(BaseModel):
    access_token: str
    token_type: str
    expires_in: int


class UsuarioRespuesta(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre_usuario: str
    rol: str
    tecnico_id: int | None


@router.post("/login", response_model=LoginRespuesta)
def iniciar_sesion(
    datos: LoginSolicitud,
    response: Response,
    db: Session = Depends(obtener_db),
):
    nombre = datos.nombre_usuario.strip().lower()

    usuario = db.scalar(
        select(Usuario).where(
            Usuario.nombre_usuario == nombre
        )
    )

    hash_guardado = (
        usuario.password_hash
        if usuario is not None
        else HASH_FICTICIO
    )

    password_correcto = verificar_password(
        datos.password,
        hash_guardado,
    )

    if (
        not password_correcto
        or usuario is None
        or not usuario.activo
    ):
        raise error_autenticacion()

    token = secrets.token_urlsafe(32)

    sesion = SesionUsuario(
        token_hash=huella_token(token),
        usuario_id=usuario.id,
        fecha_expiracion=ahora_utc() + timedelta(
            seconds=DURACION_SESION_SEGUNDOS
        ),
    )

    db.add(sesion)
    db.commit()

    response.headers["Cache-Control"] = "no-store"

    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": DURACION_SESION_SEGUNDOS,
    }


def obtener_usuario_actual(
    credenciales: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(obtener_db),
):
    if credenciales is None:
        raise error_autenticacion()

    token = credenciales.credentials

    # token_urlsafe(32) genera un token de 43 caracteres.
    if len(token) != 43:
        raise error_autenticacion()

    sesion = db.get(SesionUsuario, huella_token(token))

    if sesion is None or sesion.fecha_expiracion <= ahora_utc():
        raise error_autenticacion()

    usuario = db.get(Usuario, sesion.usuario_id)

    if usuario is None or not usuario.activo:
        raise error_autenticacion()

    return usuario


@router.get("/me", response_model=UsuarioRespuesta)
def consultar_mi_usuario(
    response: Response,
    usuario: Usuario = Depends(obtener_usuario_actual),
):
    response.headers["Cache-Control"] = "no-store"
    return usuario

@router.post("/logout", status_code=204)
def cerrar_sesion(
    usuario: Usuario = Depends(obtener_usuario_actual),
    credenciales: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(obtener_db),
):
    if credenciales is None:
        raise error_autenticacion()

    db.execute(
        delete(SesionUsuario).where(
            SesionUsuario.token_hash == huella_token(
                credenciales.credentials
            ),
            SesionUsuario.usuario_id == usuario.id,
        )
    )

    db.commit()

    return Response(
        status_code=204,
        headers={"Cache-Control": "no-store"},
    )


def requerir_administrador(
    usuario: Usuario = Depends(obtener_usuario_actual),
):
    if usuario.rol != "administrador":
        raise HTTPException(
            status_code=403,
            detail="Esta operación requiere una cuenta de administrador.",
        )
    return usuario
