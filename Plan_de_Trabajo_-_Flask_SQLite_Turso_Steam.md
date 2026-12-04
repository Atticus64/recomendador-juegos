# Plan de Trabajo: Sistema de Recomendación de Videojuegos (Estilo Steam)

**Enfoque:** Backend en Python (**Flask**) con base de datos **SQLite en desarrollo** y **Turso (libSQL) en producción**, usando la misma capa de acceso a datos. El backend expone una **API JSON** que consume un **frontend en framework JS** (vista principal), y conserva las **plantillas Jinja2** como interfaz de pruebas. Ambas interfaces usan **Tailwind CSS**.

---

## 1. Stack Tecnológico

* **Backend:** **Flask** (Python) para la API REST, el manejo de sesión y el motor de recomendación.
* **Base de Datos:**
  * **Desarrollo:** **SQLite** local (`steam_rec.db`) con el módulo estándar `sqlite3`.
  * **Producción:** **Turso** (libSQL, compatible con SQLite) con el paquete `libsql`. Su API imita la de `sqlite3`, así que el SQL y las consultas no cambian.
  * El cambio se hace **solo con variables de entorno** (`TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`), sin tocar el código de las rutas.
* **Datos semilla:** archivos **JSON** versionados en el repositorio (`data/juegos.json`, `data/usuarios_simulados.json`) que `seed.py` carga en la base (ver sección 6).
* **Cálculo matemático:** **Python puro** o **NumPy** para la similitud del coseno ajustado.
* **Frontend principal:** **Framework JS** (React o Vue) con **Vite** + **Tailwind CSS** (plugin de Vite). Consume la API con `fetch`.
* **Frontend de pruebas:** **Jinja2** + **Tailwind CSS vía CDN**. Sirve para probar rutas y el motor sin compilar el frontend JS.
* **Despliegue:** Backend en **Render** (el disco efímero ya no importa porque los datos viven en Turso) y frontend en **Vercel / Netlify / Render Static**, o servido por Flask desde `frontend/dist`.

---

## 2. Esquema de la Base de Datos

Las tablas se definen en migraciones versionadas (`backend/migrations/*.sql`), válidas tanto en SQLite como en Turso. `migrate.py` las aplica y `seed.py` carga los datos desde los JSON.

1. **`juegos`** (50–60 ítems de Steam):
   * `id` (INTEGER PRIMARY KEY)
   * `app_id` (INTEGER UNIQUE — portada directa desde los servidores de Steam)
   * `titulo` (TEXT)
   * `descripcion` (TEXT)
   * `precio` (REAL)
   * `generos` (TEXT — ej. `"RPG,Acción,Aventura"`)
2. **`usuarios`** (10 simulados + registros nuevos del profesor):
   * `id` (INTEGER PRIMARY KEY)
   * `nombre` (TEXT)
   * `generos_favoritos` (TEXT — usado para el arranque en frío)
   * `es_simulado` (INTEGER 0/1 — SQLite no tiene BOOLEAN nativo)
3. **`interacciones`** (calificaciones e historial):
   * `id` (INTEGER PRIMARY KEY)
   * `usuario_id` (INTEGER, FK → `usuarios.id`)
   * `juego_id` (INTEGER, FK → `juegos.id`)
   * `calificacion` (REAL — de 1.0 a 5.0)
   * `tipo_interaccion` (TEXT — `'ver'`, `'favorito'`, `'comprar'`, `'calificar'`)
   * `creado_en` (TEXT — `CURRENT_TIMESTAMP`)
   * `UNIQUE(usuario_id, juego_id)` para hacer *upsert* de la calificación vigente.

**Reglas de portabilidad SQLite → Turso:**
* Usar solo SQL estándar de SQLite (`INSERT ... ON CONFLICT DO UPDATE`, sin extensiones cargables).
* Parámetros con `?`, nunca concatenación de strings.
* Toda conexión se obtiene desde `db.py`; ningún otro módulo importa `sqlite3` o `libsql` directamente.

---

## 3. Estructura del Proyecto (1 solo repositorio)

```text
steam-recommender/
├── backend/
│   ├── app.py                 # Flask: registra blueprints (api + vistas Jinja)
│   ├── db.py                  # get_conn(): sqlite3 local o libsql/Turso según el entorno
│   ├── recomendador.py        # Arranque en frío + similitud del coseno ajustado
│   ├── migrate.py             # CLI: aplica migraciones y seed
│   ├── seed.py                # Carga los JSON en la base (idempotente)
│   ├── migrations/            # 0001_esquema_inicial.sql, 0002_...
│   │   └── 0001_esquema_inicial.sql  # Definición de tablas (SQLite y Turso)
│   ├── data/
│   │   ├── juegos.json        # 50–60 juegos de Steam (fuente de verdad del catálogo)
│   │   └── usuarios_simulados.json  # 10 perfiles + sus 10–15 calificaciones
│   ├── routes/
│   │   ├── api.py             # /api/... (JSON) — usado por el frontend JS
│   │   └── vistas.py          # /, /registro, /explicacion, /acerca (Jinja, pruebas)
│   ├── templates/             # Plantillas Jinja2 + Tailwind CDN
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── registro.html
│   │   ├── explicacion.html
│   │   └── acerca.html
│   ├── requirements.txt       # flask, flask-cors, numpy, libsql, python-dotenv
│   └── .env.example           # TURSO_DATABASE_URL=, TURSO_AUTH_TOKEN=, SECRET_KEY=
└── frontend/                  # Vite + React/Vue + Tailwind
    ├── src/
    │   ├── api.js             # Cliente fetch hacia /api
    │   ├── pages/             # Inicio, Registro, Explicacion, Acerca
    │   └── components/        # TarjetaJuego, Carrusel, Estrellas, TablaSimilitud
    ├── index.html
    ├── vite.config.js         # Proxy /api → Flask en desarrollo
    └── package.json
```

### `db.py` (idea central)

```python
import os

def get_conn():
    url = os.getenv("TURSO_DATABASE_URL")
    if url:  # Producción: Turso
        import libsql
        conn = libsql.connect("local_replica.db", sync_url=url,
                              auth_token=os.getenv("TURSO_AUTH_TOKEN"))
        conn.sync()
        return conn
    import sqlite3  # Desarrollo: archivo local
    conn = sqlite3.connect("steam_rec.db")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
```

> Verificar la API exacta del paquete `libsql` en la documentación de Turso al momento de implementar (modo réplica embebida vs. conexión remota directa).

---

## 4. API REST (contrato compartido)

Las vistas Jinja y el frontend JS llaman a las **mismas funciones** de `recomendador.py`; la API solo las expone en JSON.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/juegos?genero=` | Catálogo (opcionalmente filtrado) |
| `GET` | `/api/juegos/<id>` | Detalle de un juego |
| `POST` | `/api/usuarios` | Registro: `{nombre, generos_favoritos[]}` → devuelve `usuario_id` |
| `GET` | `/api/usuarios/<id>/recomendaciones` | Carrusel "Para ti" (arranque en frío o coseno ajustado) |
| `POST` | `/api/interacciones` | `{usuario_id, juego_id, tipo, calificacion?}` |
| `GET` | `/api/usuarios/<id>/explicacion` | Calificaciones, promedios por ítem y similitudes |

* Identificación del usuario: `usuario_id` guardado en `localStorage` (frontend JS) o en la sesión de Flask (Jinja).
* En desarrollo, Vite hace *proxy* de `/api` a Flask; si se despliegan en dominios distintos, activar `flask-cors` solo para el origen del frontend.

---

## 5. Cumplimiento de Requerimientos

1. **Catálogo y Usuarios Simulados:** `seed.py` carga 50–60 juegos reales de Steam y 10 usuarios con arquetipos (RPG, Shooters, Indies, Terror, etc.) con 10–15 calificaciones cada uno, todo desde los JSON de `data/`.
2. **Alta de Usuario y Arranque en Frío:** En `/registro` (Jinja) o la página Registro (JS), el evaluador ingresa su nombre y elige 2 o 3 géneros. Desde el inicio se muestran los juegos mejor calificados de esos géneros.
3. **Interacciones en Tiempo Real:** Cada tarjeta envía `POST /api/interacciones` y se actualiza el perfil:
   * **Ver detalle:** calificación implícita `3.0` (si no había calificado antes).
   * **Agregar a favoritos:** `4.0`.
   * **Comprar / Jugar:** `5.0`.
   * **Estrellas (1–5):** calificación exacta del usuario (tiene prioridad sobre las implícitas).
4. **Motor de Similitud del Coseno Ajustado:** `recomendador.py` calcula la similitud del usuario con los demás restando el promedio de cada ítem ($\bar{R}_i$):

$$\text{sim}(u, v) = \frac{\sum_{i \in I_{uv}} (R_{u,i} - \bar{R}_i)(R_{v,i} - \bar{R}_i)}{\sqrt{\sum_{i \in I_{uv}} (R_{u,i} - \bar{R}_i)^2} \sqrt{\sum_{i \in I_{uv}} (R_{v,i} - \bar{R}_i)^2}}$$

5. **Módulo de Explicabilidad:** `/explicacion` (Jinja) y la página Explicación (JS), ambas alimentadas por `GET /api/usuarios/<id>/explicacion`:
   * Tabla con las calificaciones del usuario y el promedio de cada ítem.
   * Tabla con el porcentaje de similitud contra cada uno de los 10 usuarios simulados.
   * Explicación breve del cálculo.
6. **Sección "Acerca de":** Integrantes del equipo, materia y enlaces (en ambas interfaces).

---

## 6. Decisión: ¿SQL o solo JSON?

Con 50–60 juegos estáticos, **el catálogo por sí solo no necesita una base de datos**; un JSON cargado en memoria al arrancar sería suficiente y más simple. Sin embargo, **el proyecto sí necesita una base de datos** por las partes que cambian:

| Dato | ¿Cambia en ejecución? | Almacenamiento recomendado |
|---|---|---|
| Juegos (50–60) | No | JSON en el repo como fuente → copiado a la BD por `seed.py` |
| Usuarios simulados | No | JSON en el repo → BD |
| Usuarios nuevos (profesor) | **Sí** | BD |
| Interacciones / calificaciones | **Sí** | BD |

**Por qué no usar solo JSON para todo:** escribir usuarios e interacciones en un archivo JSON tiene problemas de concurrencia (dos peticiones a la vez pueden corromperlo) y en Render el disco es efímero, así que se perderían los registros al reiniciar. Precisamente eso es lo que resuelve Turso.

**Enfoque elegido (híbrido):** los JSON son la fuente de verdad editable del catálogo y de los usuarios simulados (fáciles de revisar en Git); la base SQLite/Turso guarda todo, para poder hacer `JOIN` entre juegos, usuarios e interacciones y calcular promedios por ítem con SQL.

**Alternativa válida si se quiere simplificar más:** dejar los juegos solo en JSON (en memoria) y usar la BD únicamente para `usuarios` e `interacciones`, guardando `juego_id` sin FK. Se pierde la integridad referencial, pero el catálogo queda fuera de la BD.

---

## 7. División de Trabajo Sugerida

* **Rol 1 — Datos y Motor (`data/*.json`, `migrations/`, `migrate.py`, `seed.py`, `db.py`, `recomendador.py`):**
  * Recopilar los 50–60 juegos y los 10 usuarios simulados en JSON.
  * Crear el esquema, el *seed* y la capa `db.py` (SQLite ↔ Turso).
  * Programar el arranque en frío y la similitud del coseno ajustado, con pruebas unitarias.
* **Rol 2 — API y Plantillas de Prueba (`routes/`, `templates/`):**
  * Definir y documentar los endpoints de `/api`.
  * Maquetar las vistas Jinja + Tailwind CDN para validar el flujo completo.
* **Rol 3 (o Rol 2 en una segunda etapa) — Frontend JS (`frontend/`):**
  * Montar Vite + React/Vue + Tailwind con la estética oscura de Steam.
  * Implementar páginas y componentes consumiendo la API.
* **Cierre (todo el equipo):**
  1. Pruebas locales con SQLite y un usuario nuevo (ambas interfaces).
  2. Crear la base en Turso y ejecutar `python migrate.py --seed` contra ella.
  3. Desplegar el backend en Render con `render.yaml` y el frontend en Vercel/Netlify o servido por Flask.
  4. Redactar la hoja de presentación con el enlace.

---

## 8. Hoja de Ruta de Migración a Turso

1. Desarrollar todo con SQLite local (sin `TURSO_DATABASE_URL`).
2. Instalar la CLI de Turso, crear la base y obtener URL + token.
3. Ejecutar `python migrate.py --seed` con las variables de Turso definidas (o importar `steam_rec.db` con la CLI).
4. Configurar las mismas variables en Render (`render.yaml`) y desplegar; el arranque aplica migraciones pendientes.
5. Probar registro, interacciones y explicación contra producción.

> **Nota sobre PythonAnywhere:** en el plan gratuito el acceso a internet saliente está limitado a una lista blanca de dominios, lo que puede bloquear la conexión a Turso. Por eso se recomienda Render; si se usa PythonAnywhere, verificar antes que Turso sea accesible.
