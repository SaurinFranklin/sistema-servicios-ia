(() => {
  "use strict";

  const panel = document.querySelector("#panel-acceso");
  const formulario = document.querySelector("#formulario-acceso");
  const campos = document.querySelector("#campos-acceso");
  const nombre = document.querySelector("#usuario-acceso");
  const password = document.querySelector("#password-acceso");
  const mensaje = document.querySelector("#mensaje-acceso");
  const aplicacion = document.querySelector("#aplicacion");
  const barra = document.querySelector("#barra-sesion");
  const identidad = document.querySelector("#identidad-sesion");
  const salir = document.querySelector("#cerrar-sesion");
  const mensajeSesion = document.querySelector("#mensaje-sesion");

  // El token solo existe en memoria; una recarga requiere iniciar sesión.
  let token = null;
  let generacion = 0;
  let temporizador = null;
  let cerrando = false;

  function volverAlAcceso() {
    token = null;
    generacion++;
    clearTimeout(temporizador);
    aplicacion.hidden = true;
    barra.hidden = true;
    // La recarga elimina formularios, datos y tareas de la sesión anterior.
    window.location.reload();
  }

  async function peticion(ruta, opciones = {}) {
    if (!token || cerrando) {
      throw new Error("Inicia sesión para continuar.");
    }
    const destino = new URL(ruta, window.location.origin);
    if (destino.origin !== window.location.origin) {
      throw new Error("La sesión solo puede utilizarse con esta aplicación.");
    }
    const turno = generacion;
    const headers = new Headers(opciones.headers);
    headers.set("Authorization", `Bearer ${token}`);
    const respuesta = await fetch(destino.href, { ...opciones, headers });
    if (turno !== generacion) {
      throw new Error("La sesión cambió. Vuelve a iniciar sesión.");
    }
    if (respuesta.status === 401) {
      volverAlAcceso();
      throw new Error("La sesión terminó. Vuelve a iniciar sesión.");
    }
    return respuesta;
  }

  window.sesionAPI = Object.freeze({ fetch: peticion });

  formulario.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (campos.disabled || !formulario.reportValidity()) return;

    const datos = {
      nombre_usuario: nombre.value.trim().toLowerCase(),
      password: password.value,
    };
    campos.disabled = true;
    mensaje.classList.remove("error");
    mensaje.textContent = "Comprobando acceso…";

    try {
      let respuesta;
      try {
        respuesta = await fetch("/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(datos),
        });
      } finally {
        password.value = "";
        datos.password = "";
      }
      if (!respuesta.ok) {
        if (respuesta.status === 401) {
          throw new Error("Usuario o contraseña incorrectos, o cuenta desactivada.");
        }
        if (respuesta.status === 422) {
          throw new Error("Revisa el nombre de usuario y la contraseña.");
        }
        throw new Error(`No se pudo iniciar sesión (HTTP ${respuesta.status}).`);
      }
      const sesion = await respuesta.json();
      if (
        typeof sesion.access_token !== "string" ||
        sesion.token_type !== "bearer" ||
        !Number.isFinite(sesion.expires_in) ||
        sesion.expires_in <= 0
      ) {
        throw new Error("El servidor devolvió una sesión incompleta.");
      }
      token = sesion.access_token;
      generacion++;
      const consulta = await peticion("/auth/me");
      if (!consulta.ok) throw new Error("No se pudo consultar tu cuenta.");
      const usuario = await consulta.json();
      if (
        typeof usuario.nombre_usuario !== "string" ||
        !["administrador", "tecnico"].includes(usuario.rol)
      ) {
        throw new Error("El servidor devolvió datos de usuario incompletos.");
      }
      identidad.textContent = `${usuario.nombre_usuario} · ${
        usuario.rol === "administrador" ? "Administrador" : "Técnico"
      }`;
      for (const seccion of document.querySelectorAll("[data-solo-administrador]")) {
        seccion.hidden = usuario.rol !== "administrador";
      }
      panel.hidden = true;
      barra.hidden = false;
      aplicacion.hidden = false;
      mensaje.textContent = "";
      temporizador = setTimeout(volverAlAcceso, sesion.expires_in * 1000);
      window.dispatchEvent(new Event("sesion-iniciada"));
      document.querySelector("#titulo-aplicacion").focus();
    } catch (error) {
      token = null;
      generacion++;
      mensaje.classList.add("error");
      mensaje.textContent = error instanceof TypeError
        ? "No se pudo conectar. Comprueba que el servidor siga encendido."
        : error.message;
    } finally {
      campos.disabled = false;
    }
  });

  salir.addEventListener("click", async () => {
    if (cerrando || !token) return;
    cerrando = true;
    salir.disabled = true;
    aplicacion.inert = true;
    mensajeSesion.textContent = "Cerrando sesión…";
    try {
      const respuesta = await fetch("/auth/logout", {
        method: "POST",
        headers: { "Authorization": `Bearer ${token}` },
      });
      if (respuesta.status !== 204 && respuesta.status !== 401) {
        throw new Error("No se confirmó el cierre.");
      }
      volverAlAcceso();
    } catch {
      mensajeSesion.textContent =
        "No se confirmó el cierre. Comprueba la conexión y vuelve a intentarlo.";
    } finally {
      cerrando = false;
      salir.disabled = false;
      aplicacion.inert = false;
    }
  });
})();
