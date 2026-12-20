import os
from contextlib import asynccontextmanager
from typing import List
import bson
from bson.errors import InvalidId # type: ignore
from fastapi import Depends, FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError

import logging
from pymongo.errors import DuplicateKeyError, PyMongoError                      

logging.basicConfig(                             # definición del logger
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("gestion_usuarios")        # Nombre para el logger
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "gestion_usuarios")

async def lifespan(login: FastAPI):
    client = None
    try:
        # 1. Todo el código de conexión debe ir DENTRO del try
        # serverSelectionTimeoutMS evita que se quede colgado mucho tiempo si no hay conexión
        client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
        
        # Forzamos un ping para verificar que la conexión realmente funciona
        client.admin.command("ping")
        
        coleccion = client[MONGO_DB]["usuarios"]
        coleccion.create_index("nombre", unique=True)

        login.state.mongo_client = client
        login.state.usuarios_col = coleccion
        logger.info("Conexión establecida con Mongo")
        
        # 2. El yield mantiene la aplicación corriendo
        yield

    except PyMongoError as e:
        # 'except' siempre va en minúsculas y capturamos errores específicos de Mongo
           logger.error(f"Mongo no responde o falló al iniciar: {e}")    
           raise      
    finally:
        # 3. Solo cerramos el cliente si se llegó a crear
        if client is not None:
            logger.info("Conexión con Mongo cerrada")
    
    
login = FastAPI(title="Gestion de usuarios", version="1.0.0",lifespan=lifespan)

# Control propio de excepciones

class LoginError(Exception):
    """Error, base de la lógica de Logins."""

class UsuarioNoEncontrado(LoginError):
    """Error, usuario no encontrada"""

class UsuarioYaExiste(LoginError):
    """Error, el usuario ya existe """    
    
class PasswordNoCoinciden(LoginError):
    """Error, las contraseñas no coinciden"""
    

# Modelos Pydantic

class LoginCreate(BaseModel):
    nombre: str = Field(min_length=5, description="Nombre de usuario, 5 caracteres o más")
    password: str = Field(min_length=8, description="Contraseña, 8 caracteres o más ")
    admin: bool = False

class PasswordUpdate(BaseModel):
    password_actual: str = Field(min_length=8)
    password_nueva: str = Field(min_length=8, description="Nueva contraseña, 8 caracteres o más")

class LoginResponse(BaseModel):
    id: str
    nombre: str 
    admin: bool


# Manejar mongo
def get_usuarios_col(request: Request) -> Collection:
    return request.app.state.usuarios_col


def _consulta_id_usuario(user_id: str) -> bson.ObjectId: #_to_object_id
    try:
        return bson.ObjectId(user_id)
    except InvalidId:
        raise UsuarioNoEncontrado("Usuario no encontrado")


def _consulta_lista_usuarios(doc: dict) -> LoginResponse: # _consulta_lista_usuarios
    return LoginResponse(
        id=str(doc["_id"]),
        nombre=doc["nombre"],
        admin=doc.get("admin", False),
    )

# Implementar clase Login con lógica de negocio
# Metodos que cumplen la lógica de negocio

class LoginManager:
    def __init__(self, col: Collection):
        self._col = col

    #Crear el usuario
    def crear_usuario(self, datos: LoginCreate) -> LoginResponse:
        documento = {
            "nombre": datos.nombre,
            "password": datos.password,
            "admin": datos.admin,
        }
        try:
            resultado = self._col.insert_one(documento)
        except DuplicateKeyError:
            raise UsuarioYaExiste("El usuario ya existe")

        creado = self._col.find_one({"_id": resultado.inserted_id})
        logger.info("Usuario creado: %s (id=%s)", creado["nombre"], creado["_id"])
        return _consulta_lista_usuarios(creado)
    
        
    #Comprobar que el usuario existe, Si al consultar devuelve None no existe el usuario.
    def consultar_id_usuario(self, user_id: str) -> LoginResponse:
        id_usuario = _consulta_id_usuario(user_id)
        usuario = self._col.find_one({"_id": id_usuario})
        if usuario is None:
            raise UsuarioNoEncontrado("Usuario no encontrado")
        return _consulta_lista_usuarios(usuario)
        
    #Consultar todos los usuarios
    def consultar_usuarios(self) -> List[LoginResponse]:
        documentos = self._col.find()
        return [_consulta_lista_usuarios(doc) for doc in documentos]
    
    #Comparar passwords al actualizar
    def actualizar_password(self, user_id: str, datos: PasswordUpdate) -> LoginResponse:
        oid = _consulta_id_usuario(user_id)
        usuario = self._col.find_one({"_id": oid})
        if usuario is None:
          raise UsuarioNoEncontrado("Usuario no encontrado")

        if usuario["password"] != datos.password_actual:
            raise PasswordNoCoinciden("La contraseña actual no coincide")

        self._col.update_one({"_id": oid}, {"$set": {"password": datos.password_nueva}})
        actualizado = self._col.find_one({"_id": oid})
        logger.info(f"Usuario actualizado: {user_id}")
        return _consulta_lista_usuarios(actualizado)
    
    #Borrar usuario por id 
    def borrar_usuario(self, user_id: str) -> None:
        id_usuario = _consulta_id_usuario(user_id)
        resultado = self._col.delete_one({"_id": id_usuario})
        if resultado.deleted_count == 0:
            raise UsuarioNoEncontrado("Usuario no encontrado")
        logger.info(f"Usuario borrado: {user_id}, {resultado.deleted_count}")
                
#  Devolver 400 cuando los datos de entrada no sean válidos
# (por defecto FastAPI responde 422)
@login.exception_handler(PasswordNoCoinciden)
async def manejar_bad_request(request: Request, exc: PasswordNoCoinciden):
    logger.warning("400 en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


@login.exception_handler(UsuarioNoEncontrado)
async def manejar_no_encontrado(request: Request, exc: UsuarioNoEncontrado):
    logger.warning("404 en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


@login.exception_handler(UsuarioYaExiste)
async def manejar_duplicado(request: Request, exc: UsuarioYaExiste):
    logger.warning("409 en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

# handler para cuando se cae la BD en medio del proceso.
@login.exception_handler(PyMongoError)
async def manejar_interrupcion_bd(request: Request, exc: PyMongoError):
    logger.error("Error de BD en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content={"detail": "Error en la conexion a la BD"})

##  Devolver 400 cuando los datos de entrada no sean válidos
# (por defecto FastAPI responde 422)
@login.exception_handler(RequestValidationError)
async def manejar_validacion(request: Request, exc: RequestValidationError):
    errores = [{"campo": e["loc"], "error": e["msg"]} for e in exc.errors()]
    logger.warning("422 en %s %s: %s", request.method, request.url.path, errores)
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": errores})
      
# Implementar endpoints
# POST: Crear un usuario, partimos de la premisa de que ya existe un usuario que se llama admin para entrar la aplicacion
@login.post("/usuarios", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def crear_usuario(datos: LoginCreate, col: Collection = Depends(get_usuarios_col)):
    return LoginManager(col).crear_usuario(datos)

# GET: Consulta de todos los usuarios
@login.get("/usuarios", response_model=List[LoginResponse], status_code=status.HTTP_200_OK)
def obtener_usuarios(col: Collection = Depends(get_usuarios_col)):
    return LoginManager(col).consultar_usuarios()

# GET: Consulta de usuarios por id
@login.get("/usuarios/{user_id}", response_model=LoginResponse, status_code=status.HTTP_200_OK)
def obtener_usuario(user_id: str, col: Collection = Depends(get_usuarios_col)):
    return LoginManager(col).consultar_id_usuario(user_id)

# PUT: Actualizar la contraseña de un usuario
@login.put("/usuarios/{user_id}/actualizar", response_model=LoginResponse, status_code=status.HTTP_200_OK)
def actualizar_contraseña(
    user_id: str, datos: PasswordUpdate, col: Collection = Depends(get_usuarios_col)
):
    return LoginManager(col).actualizar_password(user_id, datos)


# DELETE: Eliminar una Login
@login.delete("/usuarios/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_usuario(user_id: str, col: Collection = Depends(get_usuarios_col)):
    LoginManager(col).borrar_usuario(user_id)
