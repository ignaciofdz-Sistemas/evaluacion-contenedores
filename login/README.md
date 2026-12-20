# API de gestión de usuarios — Docker Compose (FastAPI + MongoDB)

Práctica del módulo **Contenedores y virtualización** del Máster en IA, Cloud Computing y DevOps de Pontia.

API REST hecha en **Python y FastAPI** con un CRUD de **usuarios** (nombre, contraseña y rol de administrador). Los datos se guardan en **MongoDB**. Los dos servicios se levantan con **Docker Compose**.

---

## Arquitectura

```
            Huésped (tu PC)
                 │  http://localhost:8080
                 ▼
┌──────────────── red "Back" (bridge) ─────────────────┐
│                                                      │
│  [api-usuarios]  ──── mongodb://mongo-usuarios ───►  [mongo-usuarios]
│  FastAPI · puerto 8080          :27017               MongoDB 7
│  (imagen construida                                  │
│   desde ./login)                                     ▼
│                                              volumen "mongo_vol"
│                                              montado en /data/db
└──────────────────────────────────────────────────────┘
```

| Elemento | Valor |
|---|---|
| Servicio API | `api-usuarios`, contenedor `api-usuarios` |
| Imagen API | Se construye al lanzar el compose (`build: ./login`), sobre `python:3.14.4-slim` |
| Puerto | `8080` del huésped → `8080` del contenedor |
| Servicio BD | `mongodb`, contenedor `mongo-usuarios`, imagen `mongo:7` |
| Red | `Back` (bridge), creada por el compose |
| Comunicación | La API conecta a Mongo **por el nombre del contenedor**: `mongodb://mongo-usuarios:27017` |
| Persistencia | Volumen con nombre `mongo_vol` montado en `/data/db` |
| Puerto de Mongo | No se publica en el huésped: solo es accesible desde la red `Back` |

## Estructura del repositorio

```
.
├── docker-compose.yml
├── README.md
├── .gitignore
└── login/
    ├── Dockerfile
    ├── .dockerignore
    ├── requirements.txt     # versiones fijadas
    └── main.py              # API FastAPI
```

---

## Puesta en marcha

Requisitos: Docker con Docker Compose y el puerto **8080 libre** en el huésped.

```bash
docker compose up --build -d     # construye la imagen de la API y levanta los dos contenedores
docker compose ps                # los dos contenedores deben estar "running"
docker compose logs api-usuarios # debe aparecer "Conexión establecida con Mongo"
```

Documentación interactiva (Swagger): **http://localhost:8080/docs**

Para pararlo:

```bash
docker compose down        # para y elimina los contenedores (los datos se conservan en el volumen)
docker compose down -v     # además borra el volumen (se pierden los datos)
```

---

## Endpoints

| Método | Ruta | Descripción | Respuesta correcta |
|---|---|---|---|
| GET | `/usuarios` | Lista todos los usuarios | 200 |
| GET | `/usuarios/{user_id}` | Devuelve un usuario | 200 |
| POST | `/usuarios` | Crea un usuario | 201 |
| DELETE | `/usuarios/{user_id}` | Borra un usuario | 204 |
| PUT | `/usuarios/{user_id}/actualizar` | Cambia la contraseña (extra) | 200 |

El `user_id` es el identificador que asigna MongoDB (ObjectId), y se devuelve en el campo `id` al crear o listar usuarios.

### Modelo de datos

Alta (`POST /usuarios`):

```json
{
  "nombre": "usuario1",
  "password": "Aa123456",
  "admin": false
}
```

| Campo | Tipo | Regla |
|---|---|---|
| `nombre` | texto | Obligatorio, 5 caracteres como mínimo, único |
| `password` | texto | Obligatorio, 8 caracteres como mínimo |
| `admin` | booleano | Opcional, `false` por defecto |

Cambio de contraseña (`PUT /usuarios/{user_id}/actualizar`):

```json
{
  "password_actual": "Aa123456",
  "password_nueva": "Bb654321"
}
```

Las respuestas devuelven `id`, `nombre` y `admin`. **La contraseña no se devuelve nunca.**

### Control de errores

| Código | Cuándo |
|---|---|
| **404 Not Found** | El usuario no existe o el `id` no tiene un formato válido |
| **422 Unprocessable Entity** | Datos no válidos: falta un campo, el tipo es incorrecto (por ejemplo, un número en `nombre`) o no se cumple la longitud mínima |
| **409 Conflict** | Ya existe un usuario con ese nombre |
| **400 Bad Request** | La contraseña actual es incorrecta al intentar cambiarla |
| **503 Service Unavailable** | MongoDB no responde |

---

## Logging

La API escribe en la salida estándar, que Docker recoge:

```bash
docker compose logs -f api-usuarios
```

Formato: `fecha | nivel | logger | mensaje`

| Nivel | Qué se registra |
|---|---|
| INFO | Conexión con MongoDB al arrancar, alta, borrado y cambio de contraseña (con nombre o id del usuario) |
| WARNING | Errores 400, 404, 409 y 422, con el método, la ruta y el motivo |
| ERROR | MongoDB no disponible al arrancar o durante una petición |

Las contraseñas no se escriben nunca en el log. En los errores 422 solo se registra el campo y el motivo, no el valor enviado.

Si MongoDB no responde al arrancar, la API registra el error y se detiene en lugar de arrancar sin base de datos.

---

## Pruebas rápidas

```bash
# Crear un usuario → 201
curl -i -X POST http://localhost:8080/usuarios \
  -H "Content-Type: application/json" \
  -d '{"nombre":"usuario1","password":"Aa123456","admin":false}'

# Listar → 200
curl -i http://localhost:8080/usuarios

# Obtener uno (sustituir <id> por el devuelto al crear) → 200
curl -i http://localhost:8080/usuarios/<id>

# Usuario inexistente → 404
curl -i http://localhost:8080/usuarios/000000000000000000000000

# Nombre duplicado → 409 (repetir el primer POST)

# Número en un campo de texto → 422
curl -i -X POST http://localhost:8080/usuarios \
  -H "Content-Type: application/json" \
  -d '{"nombre":12345,"password":"Aa123456"}'

# Contraseña demasiado corta → 422
curl -i -X POST http://localhost:8080/usuarios \
  -H "Content-Type: application/json" \
  -d '{"nombre":"usuario2","password":"123"}'

# Borrar → 204 (repetirlo → 404)
curl -i -X DELETE http://localhost:8080/usuarios/<id>
```

### Prueba de persistencia

```bash
# 1. Crear uno o varios usuarios
# 2. Bajar y volver a levantar los contenedores
docker compose down
docker compose up -d
# 3. Los usuarios siguen ahí
curl http://localhost:8080/usuarios
```

---

## Limitaciones conocidas y mejoras previstas

- Las contraseñas se guardan **sin cifrar** en MongoDB. La mejora prevista es guardarlas con un hash (por ejemplo, bcrypt).
- MongoDB funciona sin usuario ni contraseña. Es aceptable porque no publica su puerto y solo es accesible desde la red interna `Back`, pero en un entorno real llevaría autenticación.
- Los endpoints no requieren autenticación. Un `/login` con control de rol (administrador o usuario) queda como ampliación.
