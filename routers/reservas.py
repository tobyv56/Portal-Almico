from fastapi import APIRouter, Request, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from typing import Annotated

from configuracion import templates
from database import get_db

import re

from routers.google_calendar import crear_evento_google

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import secrets

router = APIRouter(
    tags=["Reservas"] #seccion=reservas
)

def limpiar_reservas_viejas(): #esta fun se dedica a limpiar reservas que ya pasaron se ejecuta cada dia

    conn, cursor = get_db()

    try:
        
        repositorio = RepositorioReserva(cursor)

        repositorio.eliminar_reservas_viejas()

        conn.commit()

    except Exception as error:

        print("error en limpiar las reservas: ", repr(error))

        conn.rollback()
    
    finally:
        cursor.close()
        conn.close()

class Reserva:
    def __init__(self,facilitadora,seccion,fecha,horario,nyap,email,telefono):
        self.facilitadora = facilitadora
        self.seccion = seccion
        self.fecha = fecha
        self.horario = horario
        self.nyap = nyap
        self.email = email
        self.telefono = telefono

    def validar(self):
        if not all([
        self.facilitadora,
        self.seccion,
        self.fecha,
        self.horario,
        self.nyap,
        self.email,
        self.telefono
        ]):
            raise ValueError("Completa todos los campos")

        #telefono
        if not self.telefono.isdigit():
            raise ValueError("numero de telefono invalido")

        #email
        patron = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

        if not re.fullmatch(patron, self.email): #verifica si sigue el mismo patron 
            raise ValueError("Email inválido")

        #fecha
        zona = ZoneInfo("America/Argentina/Buenos_Aires")
        ahora = datetime.now(zona)

        fecha = date.fromisoformat(self.fecha)
        hora = time.fromisoformat(self.horario)

        #hora
        turno = datetime.combine(fecha, hora, tzinfo=zona)

        if turno <= ahora:
            raise ValueError("El turno ya pasó")

        horarios_permitidos = ["08:00", "10:00", "12:00", "14:00", "16:00"]

        if self.horario not in horarios_permitidos:
            raise ValueError("Horario fuera de los permitidos") 

class RepositorioReserva:

    def __init__(self, cursor):
        self.cursor = cursor

    def eliminar_reservas_viejas(self):
        print("Limpiando reservas viejas...")

        self.cursor.execute("""
                            DELETE FROM turno
                            WHERE fecha < CURRENT_DATE - INTERVAL '1 month'
                            """) #limpia la reservas con un intervalo de 1 mes
        return self.cursor.rowcount

    def crear_reserva(self, reserva):
        self.cursor.execute(
            """
            INSERT INTO turno (
                facilitadora,
                seccion,
                fecha,
                hora,
                nyap,
                email,
                telefono
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                reserva.facilitadora,
                reserva.seccion,
                reserva.fecha,
                reserva.horario,
                reserva.nyap,
                reserva.email,
                reserva.telefono
            )
        ) #esta consulta se dedica a construir la reserva

    def obtener_reservas(self):
        self.cursor.execute(
            """
            SELECT
                seccion,
                fecha,
                hora AS horario,
                nyap,
                email
            FROM turno
            ORDER BY fecha ASC, hora ASC
            """
        ) #esta consulta sirve para mostrarle todas las reservas en el panel del admin

        return self.cursor.fetchall()

    def obtener_horarios_ocupados(self, facilitadora, fecha):
        self.cursor.execute(
        """
        SELECT TO_CHAR(hora, 'HH24:MI') AS horario 
        FROM turno
        WHERE facilitadora = %s
          AND fecha = %s
        """, #formato de horario
        (facilitadora, fecha)
        ) #esta consulta sirve para determinar los botones desabilitados de la reserva

        filas = self.cursor.fetchall()

        return [
            fila["horario"]
            for fila in filas #va agregando los horarios ocupados (es un equivalente de un .append())
        ]

    def horario_esta_ocupado(
    self,
    facilitadora,
    fecha,
    horario
    ):
        self.cursor.execute(
        """
        SELECT 1
        FROM turno
        WHERE facilitadora = %s
          AND fecha = %s
          AND hora = %s
        LIMIT 1
        """,
        (
            facilitadora,
            fecha,
            horario
        ) #hace lo mismo que la fun anterior 
    )

        return self.cursor.fetchone() is not None #pregunta si la consulta no es vacio
    
@router.post("/reservas")
def realizar_reserva(
    request: Request,
    facilitadora: Annotated[str, Form()],
    seccion: Annotated[str, Form()],
    fecha: Annotated[str, Form()],
    horario: Annotated[str, Form()],
    nyap: Annotated[str, Form()],
    telefono: Annotated[str, Form()],
    email: Annotated[str, Form()],
    csrf_token: Annotated[str | None, Form()] = None
):
    conn = None
    cursor = None

    token_sesion = request.session.get("csrf_token")
        
    if not token_sesion or not csrf_token:
        raise HTTPException(status_code=403, detail="Falta token CSRF")
        
    if not secrets.compare_digest(token_sesion.encode(), csrf_token.encode()):
        raise HTTPException(status_code=403, detail="Token CSRF inválido")
    
    facilitadora = facilitadora.strip()
    seccion = seccion.strip()
    fecha = fecha.strip()
    horario = horario.strip()
    nyap = nyap.strip()
    email = email.strip().lower()

    telefono_normalizado = (
        telefono
        .strip() #saca los espacios
        .replace(" ", "")
        .replace("-", "")
    )

    try:
        reserva = Reserva(
                    facilitadora=facilitadora,
                    seccion=seccion,
                    fecha=fecha,
                    horario=horario,
                    nyap=nyap,
                    email=email,
                    telefono=telefono_normalizado
                )

        reserva.validar()

        conn, cursor = get_db()

        repositorio_reserva = RepositorioReserva(
            cursor
        )

        if repositorio_reserva.horario_esta_ocupado( #este flujo le salta una ventana si el horario esta ocupado
            facilitadora,
            fecha,
            horario
        ):
            return RedirectResponse( 
                (
                    "/reservas"
                    "?mensaje=Ese+horario+ya+fue+reservado"
                    "&tipo=warning"
                ),
                status_code=303
            )

        # Guardamos primero en la bdd
        repositorio_reserva.crear_reserva(
            reserva
        )

        conn.commit()

        # Después creamos el evento en Google
        try:
            evento_google = crear_evento_google(
                reserva
            )

            print(
                "EVENTO GOOGLE CREADO:",
                evento_google["id"]
            )

        except Exception as error_google:

            print(
                "ERROR GOOGLE CALENDAR:",
                repr(error_google)
            )

            return RedirectResponse(
                (
                    "/reservas"
                    "?mensaje=El+turno+se+guardo+pero+"
                    "no+se+pudo+agendar+en+Calendar"
                    "&tipo=warning"
                ),
                status_code=303
            )

        return RedirectResponse(
            (
                "/reservas"
                "?mensaje=Turno+reservado+correctamente"
                "&tipo=success"
            ),
            status_code=303
        )

    except ValueError as error:
        print("ERROR DE VALIDACION:", repr(error))

        return RedirectResponse(
            url=(
                "/reservas"
                f"?mensaje={str(error)}"
                "&tipo=warning"
            ),
            status_code=303
        )

    except Exception as error:

        if conn is not None:
            conn.rollback()

        print(
            "ERROR AL REALIZAR LA RESERVA:",
            repr(error)
        )

        return RedirectResponse(
            (
                "/reservas"
                "?mensaje=No+se+pudo+realizar+la+reserva"
                "&tipo=error"
            ),
            status_code=303
        )

    finally:

        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

@router.get("/reservas", response_class=HTMLResponse)
def mostrar_reserva(
    request: Request,
    mensaje: str | None = None,
    tipo: str | None = None
):

    if not request.session.get("csrf_token"):
        request.session["csrf_token"] = secrets.token_urlsafe(32)

    return templates.TemplateResponse(
            request=request,
            name="reservas.html",
            context={
                "mensaje": mensaje,
                "tipo": tipo,
                "csrf_token": request.session["csrf_token"]
            }
        )

@router.get("/reservas/horarios-ocupados")
def mostrar_horarios_ocupados(
    facilitadora: str,
    fecha: str
):
    conn = None
    cursor = None

    try:
        conn, cursor = get_db()

        repositorio = RepositorioReserva(cursor)

        horarios = repositorio.obtener_horarios_ocupados(
            facilitadora,
            fecha
        )

        return {
            "horarios": horarios
        }

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()
