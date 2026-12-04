-- Esquema inicial del recomendador. Válido tanto para SQLite como para Turso.
-- Las migraciones nuevas deben añadirse como 0002_..., 0003_..., etc.
-- No modificar este archivo una vez aplicado en una base: el runner guarda su checksum.

CREATE TABLE IF NOT EXISTS juegos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL UNIQUE,
    titulo TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    precio REAL NOT NULL CHECK (precio >= 0),
    generos TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    generos_favoritos TEXT NOT NULL,
    es_simulado INTEGER NOT NULL DEFAULT 0 CHECK (es_simulado IN (0, 1))
);

CREATE TABLE IF NOT EXISTS interacciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    juego_id INTEGER NOT NULL,
    calificacion REAL NOT NULL CHECK (calificacion >= 1.0 AND calificacion <= 5.0),
    tipo_interaccion TEXT NOT NULL CHECK (tipo_interaccion IN ('ver', 'favorito', 'comprar', 'calificar')),
    creado_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(usuario_id, juego_id),
    FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
    FOREIGN KEY (juego_id) REFERENCES juegos(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_interacciones_usuario ON interacciones(usuario_id);
CREATE INDEX IF NOT EXISTS idx_interacciones_juego ON interacciones(juego_id);

-- Metadatos de la aplicación (por ejemplo, el checksum del último seed aplicado).
CREATE TABLE IF NOT EXISTS app_meta (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
