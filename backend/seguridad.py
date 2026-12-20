from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


_hasher = PasswordHasher()


def crear_hash_password(password: str) -> str:
    if not 15 <= len(password) <= 128:
        raise ValueError(
            "La contraseña debe tener entre 15 y 128 caracteres."
        )

    if not password.strip():
        raise ValueError("La contraseña no puede contener solo espacios.")

    return _hasher.hash(password)


def verificar_password(password: str, password_hash: str) -> bool:
    if not 15 <= len(password) <= 128:
        return False

    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False