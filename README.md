# Sistema de Recomendación de Videojuegos (Estilo Steam)

Primera versión funcional del **motor de recomendación** y **generación de datos semilla** para un recomendador de videojuegos estilo Steam, con capa de persistencia portable entre **SQLite** (desarrollo local) y **Turso / libSQL** (producción).

---

## Qué se realizó en esta primera versión

1. **Esquema relacional portable ([backend/migrations/](backend/migrations/)):**
   * `juegos`: catálogo de Steam (`id`, `app_id`, `titulo`, `descripcion`, `precio`, `generos`).
   * `usuarios`: perfiles simulados y usuarios registrados (`id`, `nombre`, `generos_favoritos`, `es_simulado`).
   * `interacciones`: calificaciones e interacciones con restricción `UNIQUE(usuario_id, juego_id)`, `CHECK (calificacion >= 1.0 AND calificacion <= 5.0)` e índices sobre `usuario_id` y `juego_id`.

2. **Datos semilla curados:**
   * [backend/data/juegos.json](backend/data/juegos.json): **55 juegos reales de Steam** con `app_id` verificados, descripciones en español, precios en USD y 10 géneros normalizados (`Acción`, `Aventura`, `Deportes y Carreras`, `Estrategia`, `Indie`, `Plataformas`, `RPG`, `Shooter`, `Simulación`, `Terror`).
   * [backend/data/usuarios_simulados.json](backend/data/usuarios_simulados.json): **10 arquetipos de jugadores** con 13–14 calificaciones cada uno (**131 calificaciones totales** entre `1.0` y `5.0`), cubriendo los 55 juegos del catálogo (49 de ellos con 2 o más calificaciones).

3. **Capa única de acceso a datos ([backend/db.py](backend/db.py)):**
   * Cambia automáticamente entre SQLite local (`backend/steam_rec.db`) y Turso (`libsql`) mediante variables de entorno.
   * Convierte todas las filas a `dict` usando `cursor.description` para evitar incompatibilidades de `row_factory` entre `sqlite3` y `libsql`.
   * Expone `get_conn`, `connection_scope`, `query_all`, `query_one`, `execute`, `run_migrations`, `migration_status` y `backend_info`.

4. **Script de inicialización idempotente ([backend/seed.py](backend/seed.py)):**
   * Sincroniza `juegos.json` y `usuarios_simulados.json` usando `ON CONFLICT DO UPDATE` sin duplicar registros.
   * Guarda un checksum en `app_meta` y omite el seed si los JSON no cambiaron; útil para los arranques de Render.

5. **Migraciones versionadas ([backend/migrate.py](backend/migrate.py)):**
   * Aplica `migrations/*.sql` una sola vez, registra versiones y checksums en `schema_migrations`, y funciona igual en SQLite local y Turso.

6. **Motor de recomendación y explicabilidad ([backend/recomendador.py](backend/recomendador.py)):**
   * **Arranque en frío:** recomienda juegos de acuerdo con los `generos_favoritos` del usuario y su calificación promedio global cuando aún no tiene interacciones o no comparte ningún juego con los usuarios simulados.
   * **Reglas de prioridad en interacciones (`registrar_interaccion`):**
     * `calificar` (`1.0`–`5.0`): calificación explícita; siempre sobrescribe cualquier interacción previa.
     * `ver` (`3.0`), `favorito` (`4.0`) y `comprar` (`5.0`): nunca sobrescriben una calificación explícita ni rebajan una interacción implícita de mayor puntaje.
   * **Afinidad usuario-usuario (`similitud_coseno_ajustado_pares` y `calcular_similitudes`):** es la base del motor y del módulo de explicación.
     $$\text{sim}(u, v) = \frac{\sum_{i \in I_{uv}} (R_{u,i} - \bar{R}_i)(R_{v,i} - \bar{R}_i)}{\sqrt{\sum_{i \in I_{uv}} (R_{u,i} - \bar{R}_i)^2} \sqrt{\sum_{i \in I_{uv}} (R_{v,i} - \bar{R}_i)^2}}$$
     * $\bar{R}_i$ se calcula **sin el usuario activo**. Si se le incluyera, sus propias notas moverían la media: en un juego votado solo por $u$ y $v$, las desviaciones salen opuestas y $\text{sim}=-1$ aunque ambos coincidan.
     * Maneja explícitamente 0 ítems en común y denominador `0.0` (retorna `0.0` sin `NaN`).
     * Calcula también `factor_confianza = min(1.0, juegos_en_comun / 3.0)` y `similitud_ponderada` para priorizar coincidencias con mayor respaldo sin alterar el valor matemático exacto de `similitud`.
   * **Predicción: coseno ajustado usuario-usuario (solo afines) en `obtener_recomendaciones`:**
     $$\hat{R}_{u,j} = \bar{R}_j + \frac{\sum_{v \in N(u),\ \text{sim}(u,v)>0} \text{sim}(u,v)\,(R_{v,j} - \bar{R}_j)}{\sum_{v \in N(u)} |\text{sim}(u,v)|}$$
     * Solo se usan vecinos con `similitud_ponderada > 0`: es el filtrado colaborativo clásico basado en afinidad, sin incorporar oposiciones.
     * $\bar{R}_j$ es el promedio del juego **sin el usuario activo**, de modo que sus notas no sesgan su propia predicción.
     * Si no hay ningún vecino afín (el usuario discrepa de todos los arquetipos o no comparte juegos), se cae a **arranque en frío**.
     * Ordenamiento regularizado (`score_ranking = \bar{R}_j + numerador / (denominador + 0.5)`) y relleno por arranque en frío (`modo: "arranque_en_frio" | "coseno_ajustado" | "hibrido"`). El `motivo` indica con qué usuarios afines coincide cada recomendación ("Afinidad con…").
     * **Por qué solo afines.** Es el método más fiel al sistema colaborativo original: con pocos juegos en común, las correlaciones negativas son ruido y llegan a recomendar juegos ajenos al perfil. Se siguen calculando y mostrando en `/explicacion` como referencia, pero no intervienen en la predicción.
     * **Comparación con otras variantes.** El repositorio conserva ramas separadas con el enfoque ítem-ítem y con usuario-usuario usando también opuestos; cada rama documenta su propio método y sus pruebas.
   * **Explicabilidad (`obtener_explicacion`):** devuelve las calificaciones del usuario junto con $\bar{R}_i$ y la desviación $(R_{u,i} - \bar{R}_i)$ —punto **a**—, además del desglose completo de similitud frente a los 10 usuarios simulados —punto **b**—, con el signo (afín/opuesto), los juegos en común, una etiqueta de evidencia (alta/media/baja) y `usado_en_prediccion` para indicar qué vecinos influyen realmente.

7. **Pruebas unitarias ([backend/tests/test_recomendador.py](backend/tests/test_recomendador.py)):**
   * 10 pruebas automatizadas sobre cálculo manual exacto, similitud negativa, sin ítems en común, denominador cero, idempotencia del *seed*, arranque en frío, prioridad de interacciones, detección de arquetipo afín con recomendación usuario-usuario, caída a arranque en frío cuando no hay afines y exclusión del usuario activo en $\bar{R}_i$.
   * Pruebas adicionales de migraciones en [backend/tests/test_migraciones.py](backend/tests/test_migraciones.py): esquema en base nueva, idempotencia, detección de checksum alterado y seed omitido cuando los JSON no cambian. La suite completa suma 38 pruebas (incluye el modo réplica de Turso con un `libsql` simulado).

---

## Segunda etapa: API Flask + vistas Jinja de prueba

La segunda etapa añade la **API JSON** que consumirá el frontend JS y una **interfaz Jinja2 de prueba** para recorrer el flujo completo (registro, interacciones, recomendaciones y explicación) sin compilar React.

### Estructura nueva

```text
backend/
├── app.py                    # create_app(): sesión, CORS, blueprints, errores
├── routes/
│   ├── api.py                # Blueprint /api (JSON)
│   └── vistas.py             # Blueprint de vistas Jinja (sesión)
├── templates/                # base, index, registro, juego, explicacion, acerca, 404/500
└── static/app.css            # ajustes finos sobre Tailwind CDN
```

### Rutas de la API

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/salud` | Estado del servicio y motor activo (SQLite/Turso) |
| `GET` | `/api/generos` | Géneros disponibles en el catálogo |
| `GET` | `/api/juegos?genero=&q=&usuario_id=` | Catálogo filtrable y enriquecido |
| `GET` | `/api/juegos/<id>?usuario_id=` | Detalle de un juego |
| `GET` | `/api/usuarios?es_simulado=` | Listado de usuarios |
| `POST` | `/api/usuarios` | Registro: `{nombre, generos_favoritos[]}` → `201` |
| `GET` | `/api/usuarios/<id>` | Perfil |
| `GET` | `/api/usuarios/<id>/recomendaciones?limite=` | Carrusel "Para ti" |
| `POST` | `/api/interacciones` | `{usuario_id, juego_id, tipo, calificacion?}` |
| `GET` | `/api/usuarios/<id>/explicacion` | Calificaciones, promedios y similitudes |

Los errores de validación devuelven `400` y los recursos inexistentes `404`, siempre como `{"error": "..."}`. CORS se limita a los orígenes de `CORS_ORIGINS`.

### Vistas Jinja de prueba

| Ruta | Contenido |
|---|---|
| `/registro` | Alta de usuario (nombre + géneros) y acceso a perfiles existentes |
| `/` | Banner del modo activo, carrusel "Para ti" y catálogo filtrable |
| `/juego/<id>` | Detalle, acciones e historial del usuario |
| `/explicacion` | Tabla de calificaciones vs. $\bar{R}_i$ y similitudes frente a los 10 simulados |
| `/acerca` | Integrantes, materia, enlaces y guion de prueba |

Las acciones de tarjeta envían formularios `POST` (patrón PRG) y muestran un *flash* con el resultado real del motor, incluida la regla de prioridad ("se conservó la calificación explícita previa"). Los formularios usan un token CSRF de sesión (desactivable con `CSRF_ENABLED=0`).

### Cómo ejecutar la aplicación

```bash
cd backend
.venv/bin/python seed.py        # solo si aún no existe steam_rec.db
.venv/bin/python app.py         # http://127.0.0.1:5000
```

Para producción: `gunicorn -w 2 -b 0.0.0.0:8000 app:app`.

### Guion de prueba manual

1. Entra en `/registro` y crea "Profesor Demo" con `RPG` y `Aventura`.
2. El inicio muestra **arranque en frío** con los RPG/Aventura mejor valorados.
3. Pulsa una portada para registrar la vista (3.0) y abrir el detalle.
4. Marca **Favorito** (4.0) y **Comprar** (5.0) en varios juegos.
5. Califica con estrellas y luego intenta "Comprar" sobre una calificación explícita: se conserva la nota.
6. Vuelve al inicio: el modo pasa a **coseno ajustado** o **híbrido**.
7. Abre `/explicacion` y revisa desviaciones, porcentajes de similitud y confianza.
8. Repite el flujo entrando con un perfil simulado desde `/registro`.
9. Da 1★ a juegos que los simulados valoran alto (p. ej. *The Witcher 3*): el sistema los identifica como **opuestos**, pero al usar solo afines la predicción no incorpora esos contrastes. Si no queda ningún vecino afín, cae a arranque en frío; `/explicacion` marca los opuestos como "referencia" y muestra qué similitudes se usaron realmente.

---

## Estructura actual del proyecto

```text
simulacionR/
├── .gitignore
├── Plan_de_Trabajo_-_Flask_SQLite_Turso_Steam.md
├── README.md
├── render.yaml                     # Blueprint de Render
└── backend/
    ├── .env.example
    ├── .python-version
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── db.py                         # Conexión y runner de migraciones
    ├── migrate.py                    # CLI: migraciones + seed
    ├── migrations/
    │   └── 0001_esquema_inicial.sql  # Esquema base (SQLite/Turso)
    ├── seed.py                       # Carga idempotente de datos
    ├── recomendador.py
    ├── app.py                        # Flask: API + vistas
    ├── routes/
    │   ├── api.py
    │   └── vistas.py
    ├── templates/                    # Jinja2 + Tailwind CDN
    ├── static/app.css
    ├── steam_rec.db                  # Generado localmente al ejecutar seed.py (ignorado en Git)
    ├── data/
    │   ├── juegos.json               # 55 juegos de Steam
    │   └── usuarios_simulados.json   # 10 perfiles + 131 calificaciones
    └── tests/
        ├── test_recomendador.py      # Motor, seed y db
        ├── test_api.py               # Endpoints JSON
        └── test_vistas.py            # Flujo de las vistas Jinja
```

---

## Requisitos

* **Python 3.12+**.
* El motor (`db.py`, `seed.py`, `recomendador.py`) usa solo la biblioteca estándar (`sqlite3`, `json`, `math`).
* Para la API Flask y las vistas Jinja instala las dependencias de producción con `pip install -r backend/requirements.txt` (Flask, flask-cors, python-dotenv, numpy, libsql, gunicorn).
* Para desarrollar y ejecutar las pruebas usa `pip install -r backend/requirements-dev.txt` (incluye `pytest`).

---

## Cómo utilizarlo

### 1. Inicializar la base de datos local (SQLite)

Desde la raíz del repositorio:

```bash
cd backend
python migrate.py --seed
```

`migrate.py` aplica las migraciones pendientes y después siembra el catálogo. Salida esperada la primera vez:

```text
Seed completado: 55 juegos, 10 usuarios simulados, 131 calificaciones.
```

En arranques posteriores, si los JSON no cambiaron:

```text
Seed sin cambios: 55 juegos, 10 usuarios simulados, 131 calificaciones.
```

Si necesitas vaciar y regenerar los datos desde cero:

```bash
python migrate.py --reset
```

Para consultar qué migraciones están aplicadas:

```bash
python migrate.py --status
```

---

### 2. Ejecutar las pruebas

Desde `backend/`:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q
```

Incluye el motor (`test_recomendador.py`), la API (`test_api.py`), el flujo de las vistas Jinja (`test_vistas.py`) y las migraciones/seed (`test_migraciones.py`). Las pruebas usan bases SQLite en directorios temporales y fuerzan `TURSO_DATABASE_URL=""`, por lo que no modifican `backend/steam_rec.db` ni la base Turso real.

La suite del motor también puede ejecutarse con `unittest` desde la raíz del repositorio:

```bash
python3 -m unittest discover -s backend/tests -v
```

---

### 3. Probar el motor desde Python

Puedes interactuar directamente con [backend/recomendador.py](backend/recomendador.py) una vez ejecutado `seed.py`:

```python
import sys
sys.path.insert(0, "backend")

import recomendador

# 1. Crear un usuario nuevo (arranque en frío)
usuario = recomendador.crear_usuario("Evaluador", ["RPG", "Aventura"])

# 2. Ver recomendaciones iniciales (modo: arranque_en_frio)
recs_iniciales = recomendador.obtener_recomendaciones(usuario["id"], limite=5)
print("Modo inicial:", recs_iniciales["modo"])
for j in recs_iniciales["recomendaciones"]:
    print("-", j["titulo"], j["puntuacion_predicha"], j["motivo"])

# 3. Registrar interacciones / calificaciones
catalogo = {j["app_id"]: j["id"] for j in recomendador.listar_juegos()}
recomendador.registrar_interaccion(usuario["id"], catalogo[292030], "calificar", 5.0)  # The Witcher 3
recomendador.registrar_interaccion(usuario["id"], catalogo[1245620], "calificar", 5.0) # Elden Ring
recomendador.registrar_interaccion(usuario["id"], catalogo[1086940], "calificar", 5.0) # Baldur's Gate 3
recomendador.registrar_interaccion(usuario["id"], catalogo[730], "calificar", 1.5)     # Counter-Strike 2

# 4. Consultar similitudes y recomendaciones actualizadas
recs_colaborativas = recomendador.obtener_recomendaciones(usuario["id"], limite=5)
print("\nModo actualizado:", recs_colaborativas["modo"])
for j in recs_colaborativas["recomendaciones"]:
    print("-", j["titulo"], j["puntuacion_predicha"], j["motivo"])

# 5. Consultar datos de explicabilidad (para tablas de usuario y similitud)
explicacion = recomendador.obtener_explicacion(usuario["id"])
for s in explicacion["similitudes"]:
    print(f"{s['nombre']}: sim={s['similitud']:+.4f} ({s['porcentaje']}%) | en común={s['juegos_en_comun']}")
```

---

### 4. Configuración de entorno (SQLite vs Turso)

Copia [backend/.env.example](backend/.env.example) a `backend/.env` si deseas configurar rutas personalizadas o conectar con Turso:

* **Desarrollo (SQLite local):** deja `TURSO_DATABASE_URL` vacío. Por defecto usa `backend/steam_rec.db` (o la ruta definida en `SQLITE_DB_PATH`).
* **Producción (Turso):** instala `libsql` (`pip install -r backend/requirements.txt`) y define:
  ```env
  TURSO_DATABASE_URL=libsql://tu-base.turso.io
  TURSO_AUTH_TOKEN=tu-token
  TURSO_USE_REPLICA=0
  ```
  Luego ejecuta `python migrate.py --seed` con esas variables activas para crear el esquema y cargar los datos en Turso.

> `migrate.py` y `seed.py --if-needed` cargan `backend/.env` automáticamente. El resto de la aplicación también lo hace al importar `app.py`.

---

### 5. Migraciones

Las migraciones viven en [backend/migrations/](backend/migrations/) y se aplican en orden alfabético:

```text
0001_esquema_inicial.sql
0002_descripcion_corta.sql
```

Reglas:

* Una migración ya aplicada **no se modifica**: el runner guarda su checksum y falla si cambia.
* Para cambiar el esquema, crea un archivo nuevo con el siguiente número.
* El baseline usa `CREATE TABLE IF NOT EXISTS`, por lo que una base creada con el antiguo `schema.sql` se adopta sin perder datos.
* Las migraciones se ejecutan con `python migrate.py`; los tests las aplican automáticamente vía `run_seed()`.

---

### 6. Despliegue en Render + Turso

#### 6.1 Crear la base en Turso

```bash
turso auth login
turso db create recomendador-juegos
turso db show recomendador-juegos --url
turso db tokens create recomendador-juegos
```

Guarda la URL (`libsql://...`) y el token. Puedes aplicarlos desde local antes del primer deploy:

```bash
cd backend
TURSO_DATABASE_URL="libsql://..." TURSO_AUTH_TOKEN="..." python migrate.py --seed
```

#### 6.2 Blueprint de Render

El repositorio incluye [render.yaml](render.yaml). Crea un Blueprint en Render apuntando a este repositorio y completa los secretos que Render solicitará:

| Variable | Valor |
|---|---|
| `TURSO_DATABASE_URL` | URL de Turso (`libsql://...`) |
| `TURSO_AUTH_TOKEN` | Token de Turso |
| `TURSO_USE_REPLICA` | `1` |
| `SECRET_KEY` | Generada automáticamente por Render |
| `CSRF_ENABLED` | `1` |
| `PYTHON_VERSION` | `3.12.10` |

Configuración principal:

* **Root directory:** `backend`
* **Build command:** `pip install -r requirements.txt`
* **Start command:** `python migrate.py --seed && gunicorn --bind 0.0.0.0:$PORT --worker-class gthread --workers 1 --threads 4 --timeout 60 app:app`
* **Health check:** `/api/salud`

En el plan **free** de Render no existe `preDeployCommand`, por eso las migraciones se ejecutan en el arranque. El seed es condicional, así que los reinicios y cold starts no reescriben el catálogo. En un plan de pago puedes mover `python migrate.py --seed` a `preDeployCommand` y dejar solo Gunicorn en `startCommand`.

`TURSO_USE_REPLICA=1` activa la **réplica embebida**: cada proceso guarda una copia local de la base (`local_replica_<pid>.db`), la sincroniza una vez al arrancar y después de cada escritura. Las lecturas (catálogo, similitudes, recomendaciones) se hacen sobre el archivo local, sin viajes a Turso; las escrituras van al primario. Que el disco de Render sea efímero no importa: la réplica es una caché y se reconstruye en cada arranque.

Se usa **un solo worker** (con 4 threads): con dos procesos, cada uno tendría su propia réplica y lo que escribe uno no se vería en el otro hasta su siguiente sincronización. Con `TURSO_USE_REPLICA=0` se vuelve al modo remoto (una conexión a Turso por consulta).

#### 6.3 Frontend y CORS

Cuando despliegues el frontend, añade su origen a `CORS_ORIGINS` (separado por comas). Las vistas Jinja servidas por Flask no necesitan CORS porque son del mismo origen.

#### 6.4 Comprobar el despliegue

```bash
curl https://TU-SERVICIO.onrender.com/api/salud
```

Debe devolver el estado `ok` y el motor `turso`. Si falla, revisa los logs del deploy: el arranque se detiene si una migración o el seed fallan.

---

## Próximas etapas según el plan

De acuerdo con [Plan_de_Trabajo_-_Flask_SQLite_Turso_Steam.md](Plan_de_Trabajo_-_Flask_SQLite_Turso_Steam.md), quedan pendientes:

* Frontend principal en React + Vite + Tailwind CSS (`frontend/`), consumiendo la API ya disponible.
* Completar el despliegue en Render con la cuenta real y verificar el health check (`/api/salud`).
* Sustituir los enlaces placeholder de `/acerca` por las URLs definitivas.
