import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from autenticacion import ahora_utc
from database import Base, obtener_db
from models import (
    Cliente,
    Equipo,
    HistorialEstado,
    HistorialEstimacion,
    ObservacionTecnica,
    Orden,
    SesionUsuario,
    Tecnico,
    Usuario,
)
from seguridad import crear_hash_password


class PruebasAutenticacion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "Frase ficticia para pruebas de acceso"
        cls.password_hash = crear_hash_password(cls.password)

    def setUp(self):
        motor = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(motor.dispose)
        Base.metadata.create_all(motor)
        self.Sesion = sessionmaker(bind=motor)

        def db_prueba():
            with self.Sesion() as db:
                yield db

        anteriores = main.app.dependency_overrides.copy()
        self.addCleanup(
            setattr, main.app, "dependency_overrides", anteriores
        )
        main.app.dependency_overrides[obtener_db] = db_prueba
        self.enterContext(patch("main.cargar_modelos"))
        self.api = self.enterContext(TestClient(main.app))

        with self.Sesion() as db:
            usuario = Usuario(
                nombre_usuario="admin_prueba",
                password_hash=self.password_hash,
                rol="administrador",
                activo=True,
                tecnico_id=None,
            )
            db.add(usuario)
            db.commit()
            self.usuario_id = usuario.id

    def login(self):
        respuesta = self.api.post(
            "/auth/login",
            json={
                "nombre_usuario": "admin_prueba",
                "password": self.password,
            },
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.headers["Cache-Control"], "no-store")
        datos = respuesta.json()
        self.assertEqual(datos["token_type"], "bearer")
        self.assertEqual(datos["expires_in"], 3600)
        return {"Authorization": "Bearer " + datos["access_token"]}

    def comprobar_401(self, respuesta):
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta.headers["WWW-Authenticate"], "Bearer")

    def test_login_y_consulta_sin_exponer_password(self):
        headers = self.login()
        respuesta = self.api.get("/auth/me", headers=headers)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {
            "id": self.usuario_id,
            "nombre_usuario": "admin_prueba",
            "rol": "administrador",
            "tecnico_id": None,
        })
        with self.Sesion() as db:
            sesion = db.scalar(select(SesionUsuario))
            self.assertIsNotNone(sesion)
            token = headers["Authorization"].split(" ", 1)[1]
            self.assertNotEqual(sesion.token_hash, token)
            self.assertEqual(len(sesion.token_hash), 64)

    def test_login_rechaza_credenciales_incorrectas(self):
        errores = []
        casos = [
            ("admin_prueba", "Una frase incorrecta para probar"),
            ("usuario_inexistente", self.password),
        ]
        for nombre, password in casos:
            with self.subTest(usuario=nombre):
                respuesta = self.api.post("/auth/login", json={
                    "nombre_usuario": nombre,
                    "password": password,
                })
                self.comprobar_401(respuesta)
                errores.append(respuesta.json())
        self.assertEqual(errores[0], errores[1])
        with self.Sesion() as db:
            self.assertIsNone(db.scalar(select(SesionUsuario)))

    def test_rechaza_token_ausente_inventado_o_alterado(self):
        valido = self.login()
        valor = valido["Authorization"]
        alterado = valor[:-1] + ("A" if valor[-1] != "A" else "B")
        casos = [
            {},
            {"Authorization": "Bearer corto"},
            {"Authorization": "Bearer " + "x" * 43},
            {"Authorization": alterado},
        ]
        for numero, headers in enumerate(casos):
            with self.subTest(caso=numero):
                self.comprobar_401(
                    self.api.get("/auth/me", headers=headers)
                )

    def test_sesion_vence_al_cumplirse_una_hora(self):
        inicio = ahora_utc()
        with patch("autenticacion.ahora_utc", return_value=inicio):
            headers = self.login()
        antes = inicio + timedelta(seconds=3599)
        with patch("autenticacion.ahora_utc", return_value=antes):
            self.assertEqual(
                self.api.get("/auth/me", headers=headers).status_code, 200
            )
        vencimiento = inicio + timedelta(seconds=3600)
        with patch("autenticacion.ahora_utc", return_value=vencimiento):
            self.comprobar_401(
                self.api.get("/auth/me", headers=headers)
            )

    def test_logout_invalida_solo_la_sesion_utilizada(self):
        primera = self.login()
        segunda = self.login()
        respuesta = self.api.post("/auth/logout", headers=primera)
        self.assertEqual(respuesta.status_code, 204)
        self.assertEqual(respuesta.content, b"")
        self.comprobar_401(self.api.get("/auth/me", headers=primera))
        self.assertEqual(
            self.api.get("/auth/me", headers=segunda).status_code, 200
        )
        self.comprobar_401(self.api.post("/auth/logout", headers=primera))

    def test_usuario_inactivo_no_puede_acceder(self):
        headers = self.login()
        with self.Sesion() as db:
            usuario = db.get(Usuario, self.usuario_id)
            usuario.activo = False
            db.commit()
        self.comprobar_401(self.api.get("/auth/me", headers=headers))
        respuesta = self.api.post("/auth/login", json={
            "nombre_usuario": "admin_prueba",
            "password": self.password,
        })
        self.comprobar_401(respuesta)


    def preparar_altas(self):
        # Registros previos válidos para que un rechazo no dependa de IDs inexistentes.
        with self.Sesion() as db:
            cliente = Cliente(
                nombre="Cliente previo de prueba",
                dni="90000002",
                telefono="900000002",
            )
            db.add(cliente)
            db.flush()
            equipo = Equipo(
                cliente_id=cliente.id,
                tipo="laptop",
                marca="Marca de prueba",
                modelo="Modelo de prueba",
            )
            db.add(equipo)
            db.commit()
            cliente_id, equipo_id = cliente.id, equipo.id
        return [
            ("/clientes", {
                "nombre": "Cliente nuevo de prueba",
                "dni": "90000003",
                "telefono": "900000003",
            }),
            ("/equipos", {
                "cliente_id": cliente_id,
                "tipo": "pc",
                "marca": "Marca de prueba",
                "modelo": "Otro modelo",
            }),
            ("/ordenes", {
                "equipo_id": equipo_id,
                "descripcion_falla": "El equipo no enciende.",
                "prioridad": "media",
            }),
        ]

    def contar_registros(self):
        with self.Sesion() as db:
            return tuple(
                db.scalar(select(func.count()).select_from(modelo))
                for modelo in (Cliente, Equipo, Orden, HistorialEstado)
            )

    def convertir_usuario_en_tecnico(self):
        with self.Sesion() as db:
            tecnico = Tecnico(
                nombre="Técnico de permisos",
                especialidad="hardware",
                anios_experiencia=2,
            )
            db.add(tecnico)
            db.flush()
            usuario = db.get(Usuario, self.usuario_id)
            usuario.rol = "tecnico"
            usuario.tecnico_id = tecnico.id
            db.commit()

    def test_administrador_puede_crear_cliente_equipo_y_orden(self):
        altas = self.preparar_altas()
        antes = self.contar_registros()
        headers = self.login()
        for ruta, datos in altas:
            with self.subTest(ruta=ruta):
                respuesta = self.api.post(ruta, json=datos, headers=headers)
                self.assertEqual(respuesta.status_code, 201, respuesta.text)
                self.assertGreater(respuesta.json()["id"], 0)
        self.assertEqual(self.contar_registros(), tuple(n + 1 for n in antes))

    def test_altas_sin_sesion_no_guardan_datos(self):
        altas = self.preparar_altas()
        antes = self.contar_registros()
        for ruta, datos in altas:
            with self.subTest(ruta=ruta):
                self.comprobar_401(self.api.post(ruta, json=datos))
        self.assertEqual(self.contar_registros(), antes)

    def test_tecnico_no_puede_crear_cliente_equipo_ni_orden(self):
        altas = self.preparar_altas()
        self.convertir_usuario_en_tecnico()
        headers = self.login()
        self.assertEqual(
            self.api.get("/auth/me", headers=headers).json()["rol"], "tecnico"
        )
        antes = self.contar_registros()
        for ruta, datos in altas:
            with self.subTest(ruta=ruta):
                respuesta = self.api.post(ruta, json=datos, headers=headers)
                self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(self.contar_registros(), antes)

    def test_cambio_de_rol_se_aplica_a_la_sesion_existente(self):
        altas = self.preparar_altas()
        headers = self.login()
        self.assertEqual(
            self.api.get("/auth/me", headers=headers).json()["rol"], "administrador"
        )
        self.convertir_usuario_en_tecnico()
        antes = self.contar_registros()
        for ruta, datos in altas:
            with self.subTest(ruta=ruta):
                respuesta = self.api.post(ruta, json=datos, headers=headers)
                self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(self.contar_registros(), antes)


    def crear_orden_de_prueba(self):
        # Insertamos la orden directamente para aislar las pruebas
        # de permisos de las reglas de creación de registros.
        with self.Sesion() as db:
            cliente = Cliente(
                nombre="Cliente de permisos",
                dni="90000010",
                telefono="900000010",
            )
            db.add(cliente)
            db.flush()
            equipo = Equipo(
                cliente_id=cliente.id,
                tipo="laptop",
                marca="Marca de prueba",
                modelo="Modelo de prueba",
            )
            db.add(equipo)
            db.flush()
            tecnico = Tecnico(
                nombre="Técnico de la orden",
                especialidad="hardware",
                anios_experiencia=3,
            )
            db.add(tecnico)
            db.flush()
            fecha = datetime.now()
            orden = Orden(
                equipo_id=equipo.id,
                descripcion_falla="El equipo no enciende.",
                prioridad="media",
                estado="recibido",
                fecha_ingreso=fecha,
            )
            orden.historial.append(
                HistorialEstado(estado="recibido", fecha=fecha)
            )
            db.add(orden)
            db.commit()
            return orden.id, tecnico.id

    def estado_guardado(self, orden_id):
        with self.Sesion() as db:
            orden = db.get(Orden, orden_id)
            return (
                orden.estado,
                orden.tecnico_id,
                orden.categoria_falla,
                orden.costo_real,
                db.scalar(
                    select(func.count())
                    .select_from(ObservacionTecnica)
                    .where(ObservacionTecnica.orden_id == orden_id)
                ),
                db.scalar(
                    select(func.count())
                    .select_from(HistorialEstimacion)
                    .where(HistorialEstimacion.orden_id == orden_id)
                ),
            )

    def test_consultas_sin_sesion_no_devuelen_datos(self):
        orden_id, _ = self.crear_orden_de_prueba()
        casos = [
            ("GET", "/ordenes", None),
            ("GET", f"/ordenes/{orden_id}", None),
            ("GET", f"/ordenes/{orden_id}/detalle", None),
            ("GET", f"/ordenes/{orden_id}/historial", None),
            ("GET", "/clientes", None),
            ("GET", "/equipos", None),
            ("GET", "/tecnicos", None),
        ]
        for metodo, ruta, cuerpo in casos:
            with self.subTest(ruta=ruta):
                self.comprobar_401(
                    self.api.request(metodo, ruta, json=cuerpo)
                )

    def test_modificaciones_sin_sesion_no_guardan_cambios(self):
        orden_id, tecnico_id = self.crear_orden_de_prueba()
        antes = self.estado_guardado(orden_id)
        casos = [
            ("PATCH", f"/ordenes/{orden_id}/diagnostico", {
                "tecnico_id": tecnico_id,
                "categoria_falla": "bateria",
            }),
            ("PATCH", f"/ordenes/{orden_id}/estado", {
                "estado": "en_reparacion",
            }),
            ("POST", f"/ordenes/{orden_id}/observaciones", {
                "texto": "Observación que no debe guardarse.",
            }),
            ("POST", f"/ordenes/{orden_id}/estimacion", {
                "num_repuestos": 1,
            }),
            ("PATCH", f"/ordenes/{orden_id}/costo-real", {
                "costo_real": 150,
            }),
        ]
        for metodo, ruta, cuerpo in casos:
            with self.subTest(ruta=ruta):
                self.comprobar_401(
                    self.api.request(metodo, ruta, json=cuerpo)
                )
        self.assertEqual(self.estado_guardado(orden_id), antes)

    def test_tecnico_consulta_y_modifica_ordenes(self):
        orden_id, tecnico_id = self.crear_orden_de_prueba()
        self.convertir_usuario_en_tecnico()
        headers = self.login()

        self.assertEqual(
            self.api.get("/ordenes", headers=headers).status_code, 200
        )

        respuesta = self.api.patch(
            f"/ordenes/{orden_id}/diagnostico",
            headers=headers,
            json={
                "tecnico_id": tecnico_id,
                "categoria_falla": "bateria",
            },
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)

        respuesta = self.api.post(
            f"/ordenes/{orden_id}/observaciones",
            headers=headers,
            json={"texto": "El técnico registra su hallazgo."},
        )
        self.assertEqual(respuesta.status_code, 201, respuesta.text)

        # Las altas siguen reservadas al administrador.
        for ruta, datos in self.preparar_altas():
            with self.subTest(ruta=ruta):
                self.assertEqual(
                    self.api.post(ruta, headers=headers, json=datos).status_code,
                    403,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
