from typing import Annotated

import cloudinary.uploader

from fastapi import (
    APIRouter,
    File,
    Form,
    Request,
    UploadFile,
    Depends,
    HTTPException
)
from fastapi.responses import HTMLResponse, RedirectResponse

from configuracion import templates
from database import get_db
from routers.usuarios import (Usuario,obtener_usuario_actual)

import traceback

import secrets


router = APIRouter(
    tags=["Secciones"] #seccion=talleres sirve para agrupar los endpoints
)

def contexto_sesion(request: Request): #devuelve el idUsuario y el rol
    id_usuario = request.session.get("idusuario")
    rol_usuario = request.session.get("rol")
    
    return {
        "idusuario": id_usuario,
        "rol_usuario": rol_usuario,
        "usuario_logueado": id_usuario is not None, #pregunta si es el id es null
        "es_admin": rol_usuario == "admin"
    }

@router.get("/infoSecciones", response_class=HTMLResponse)
def mostrar_seccion(request: Request):

    conn, cursor = get_db()

    try:

        repositorio = RepositorioSeccion(cursor)

        secciones = repositorio.obtener_todos() #devuelve todas las secciones

        return templates.TemplateResponse(
            request=request,
            name="infoSecciones.html",
            context={
                **contexto_sesion(request), #convierte todo en context
                "secciones": secciones
            }
        )

    finally:
        cursor.close()
        conn.close()

@router.post("/creacion_seccion")
def crear_seccion(
                 request: Request,
                 nombre: Annotated[str, Form()],
                 descripcion: Annotated[str, Form()],
                 imagen: Annotated[UploadFile, File()],
                 usuarioActual:Annotated[
                         Usuario,
                         Depends(obtener_usuario_actual) #lo convierte en un objeto tipo Usuario
                     ],
                 csrf_token: Annotated[str | None, Form()] = None):

    if not usuarioActual.tiene_permisos(): #se dedica a ver si no es rol admin no puede crear ni eliminar secciones
        return RedirectResponse(
            url="/cursos?mensaje=No+tenes+permisos&tipo=error", #
            status_code=303
        )

    token_sesion = request.session.get("csrf_token")

    if not token_sesion or not csrf_token:
        raise HTTPException(status_code=403, detail="Falta token CSRF")

    if not secrets.compare_digest(token_sesion.encode(), csrf_token.encode()):
        raise HTTPException(status_code=403, detail="Token CSRF inválido")
    
    conn = None
    cursor = None

    #manejo de try para garantizar el control completo de la conexion
    try:
        conn, cursor = get_db()
        repositorio_seccion = RepositorioSeccion(cursor)
        resultado = cloudinary.uploader.upload( #sube la imagen a cloudinary
                    imagen.file,
                    folder="portal-almico/creacionSeccion",
                    resource_type="image"
                )

        idImagen = resultado["public_id"]
        seccion = Seccion( #crea el objeto Seccion
            nombre= nombre,
            descripcion= descripcion,
            imagen = resultado["secure_url"]
        )

        seccion.validar()
        repositorio_seccion.crear_seccion(seccion,idImagen)
        
        conn.commit()

    except Exception as error:

        traceback.print_exc()

        if conn is None:
            conn.rollback()

        return RedirectResponse(
            url="/infoSecciones?mensaje=No+se+pudo+crear+la+seccion&tipo=error",
            status_code=303
        )

    finally:

        if cursor is not None:
            conn.close()

        if conn is not None:
            conn.close() 

    return RedirectResponse(
                url=(
                    "/infoSecciones"
                    "?mensaje=Seccion+creado+correctamente"
                    "&tipo=success"
                ),
                status_code=303
            )

@router.post("/eliminar_seccion/{id_seccion}")
def eliminar_seccion(
    request: Request,
    id_seccion: int,
    usuario_actual: Annotated[
        Usuario,
        Depends(obtener_usuario_actual)
    ],
    csrf_token: Annotated[str | None, Form()] = None
):
    if not usuario_actual.tiene_permisos():
        return RedirectResponse(
            "/infoSecciones?mensaje=No+tenes+permisos&tipo=error",
            status_code=303
        )

    if not usuario_actual.tiene_permisos():
        raise HTTPException(status_code=403)

    token_sesion = request.session.get("csrf_token")

    if not token_sesion or not csrf_token:
        raise HTTPException(status_code=403, detail="Falta token CSRF")

    if not secrets.compare_digest(token_sesion.encode(), csrf_token.encode()):
        raise HTTPException(status_code=403, detail="Token CSRF inválido")

    conn = None
    cursor = None

    try:
        conn, cursor = get_db()
        repositorio_seccion = RepositorioSeccion(cursor)

        id_imagen = repositorio_seccion.obtener_public_id(id_seccion)

        fue_eliminada = repositorio_seccion.eliminar_seccion(id_seccion)

        if not fue_eliminada:
            conn.rollback()

            return RedirectResponse(
                "/infoSecciones?mensaje=La+seccion+no+existe&tipo=error",
                status_code=303
            )

        conn.commit()

        if id_imagen:
            try:
                resultado = cloudinary.uploader.destroy(id_imagen)

                if resultado.get("result") != "ok":
                    print("ERROR CLOUDINARY:", id_imagen, resultado)

                    return RedirectResponse(
                        "/infoSecciones?mensaje=Seccion+eliminada+pero+fallo+Cloudinary&tipo=warning",
                        status_code=303
                    )

            except Exception as error:
                print("ERROR CLOUDINARY:", id_imagen, repr(error))

                return RedirectResponse(
                    "/infoSecciones?mensaje=Seccion+eliminada+pero+fallo+Cloudinary&tipo=warning",
                    status_code=303
                )

        return RedirectResponse(
            "/infoSecciones?mensaje=Seccion+eliminada+correctamente&tipo=success",
            status_code=303
        )

    except Exception as error:
        print("ERROR AL ELIMINAR SECCION:", repr(error))

        if conn is not None:
            conn.rollback()

        return RedirectResponse(
            "/infoSecciones?mensaje=No+se+pudo+eliminar+la+seccion&tipo=error",
            status_code=303
        )

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

class Seccion:

    def __init__(
        self,
        nombre,
        descripcion,
        imagen
    ):
        self.nombre = nombre
        self.descripcion = descripcion
        self.imagen = imagen

    def validar(self):
            if not self.nombre or not self.nombre.strip(): 
                raise ValueError("El nombre de la seccion no puede estar vacío")
    
            if not self.descripcion or not self.descripcion.strip():
                raise ValueError("La descripción no puede estar vacía")
     
            if not self.imagen or not self.imagen.strip():
                raise ValueError("La imagen no puede estar vacía")

class RepositorioSeccion:

    def __init__(self, cursor):
            self.cursor = cursor
    
    def obtener_todos(self):
            self.cursor.execute("""
                SELECT *
                FROM seccion
                ORDER BY idseccion
            """)  #devuelve todas las secciones
    
            return self.cursor.fetchall()

    def crear_seccion(self,seccion,id_imagen):
            self.cursor.execute( #crea la seccion en la bdd
                        """
                        INSERT INTO seccion
                            (nombreseccion, descripcion, imagen,public_id)
                        VALUES
                            (%s, %s, %s, %s)
                        """,
                        (
                            seccion.nombre,
                            seccion.descripcion,
                            seccion.imagen,
                            id_imagen
                        )
                    )
    
    def eliminar_seccion(self, id_seccion):
        self.cursor.execute(
        """
        DELETE FROM seccion
        WHERE idseccion = %s
        """,
        (id_seccion,)
        )

        return self.cursor.rowcount > 0

    def obtener_public_id(self, id_seccion):
        self.cursor.execute(
            """
            SELECT public_id
            FROM seccion
            WHERE idseccion = %s
            """,
            (id_seccion,)
        )

        fila = self.cursor.fetchone()

        if fila is None:
            return None

        return fila["public_id"]
