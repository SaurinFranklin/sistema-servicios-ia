import re
from getpass import getpass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database import SessionLocal
from models import Usuario
from seguridad import crear_hash_password


def main():
    nombre = input("Nombre de usuario: ").strip().lower()

    if not re.fullmatch(r"[a-z0-9_.-]{3,50}", nombre):
        raise SystemExit(
            "Usa entre 3 y 50 caracteres: letras sin tilde, "
            "números, punto, guion o guion bajo."
        )

    with SessionLocal() as db:
        existente = db.scalar(
            select(Usuario).where(
                Usuario.nombre_usuario == nombre
            )
        )

        if existente is not None:
            raise SystemExit(
                "Ese nombre de usuario ya existe. No se modificó la cuenta."
            )

        password = getpass("Contraseña (15 a 128 caracteres): ")
        confirmacion = getpass("Repite la contraseña: ")

        if password != confirmacion:
            raise SystemExit("Las contraseñas no coinciden.")

        try:
            password_hash = crear_hash_password(password)
        except ValueError as error:
            raise SystemExit(str(error)) from None

        usuario = Usuario(
            nombre_usuario=nombre,
            password_hash=password_hash,
            rol="administrador",
            activo=True,
            tecnico_id=None,
        )

        db.add(usuario)

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise SystemExit(
                "No se pudo crear la cuenta por un conflicto "
                "con las restricciones de la base de datos."
            ) from None

    print(f"Administrador creado: {nombre}")


if __name__ == "__main__":
    main()