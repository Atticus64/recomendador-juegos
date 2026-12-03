"""Motor de recomendación de videojuegos: arranque en frío y similitud del coseno ajustado."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from db import query_all, query_one, execute

IMPLICIT_RATINGS: dict[str, float] = {
    "ver": 3.0,
    "favorito": 4.0,
    "comprar": 5.0,
}
VALID_INTERACTION_TYPES = set(IMPLICIT_RATINGS) | {"calificar"}


def steam_header_url(app_id: int) -> str:
    """Devuelve la URL oficial de portada horizontal de Steam para un AppID."""
    return f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{app_id}/header.jpg"


def _parse_csv_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def calcular_promedios_items(
    *,
    excluir_usuario_id: int | None = None,
    db_path: str | Path | None = None,
) -> dict[int, dict[str, Any]]:
    """Calcula el promedio R̄_i y el total de votos para cada juego con interacciones.

    Con `excluir_usuario_id`, R̄_i se calcula sin ese usuario: si se incluyera al usuario
    activo, sus propias notas empujarían la media y sesgarían su similitud hacia negativo.
    """
    rows = query_all(
        """
        SELECT juego_id, AVG(calificacion) AS promedio, COUNT(*) AS total
        FROM interacciones
        WHERE ? IS NULL OR usuario_id != ?
        GROUP BY juego_id
        """,
        (excluir_usuario_id, excluir_usuario_id),
        db_path=db_path,
    )
    return {
        int(row["juego_id"]): {
            "promedio": float(row["promedio"]),
            "total": int(row["total"]),
        }
        for row in rows
    }


def _enriquecer_juego(
    row: dict[str, Any],
    promedios: Mapping[int, dict[str, Any]],
    interacciones_usuario: Mapping[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    juego_id = int(row["id"])
    stats = promedios.get(juego_id, {"promedio": 0.0, "total": 0})
    interaccion = interacciones_usuario.get(juego_id) if interacciones_usuario else None
    return {
        "id": juego_id,
        "app_id": int(row["app_id"]),
        "titulo": row["titulo"],
        "descripcion": row["descripcion"],
        "precio": float(row["precio"]),
        "generos": _parse_csv_list(row["generos"]),
        "imagen_url": steam_header_url(int(row["app_id"])),
        "promedio_calificacion": round(float(stats["promedio"]), 2),
        "total_votos": int(stats["total"]),
        "interaccion_usuario": interaccion,
    }


def _mapa_interacciones_usuario(
    usuario_id: int,
    *,
    db_path: str | Path | None = None,
) -> dict[int, dict[str, Any]]:
    rows = query_all(
        """
        SELECT juego_id, calificacion, tipo_interaccion, creado_en
        FROM interacciones
        WHERE usuario_id = ?
        """,
        (usuario_id,),
        db_path=db_path,
    )
    return {
        int(row["juego_id"]): {
            "calificacion": float(row["calificacion"]),
            "tipo_interaccion": row["tipo_interaccion"],
            "creado_en": row["creado_en"],
        }
        for row in rows
    }


def listar_generos(*, db_path: str | Path | None = None) -> list[str]:
    """Devuelve la lista ordenada de géneros únicos existentes en el catálogo."""
    rows = query_all("SELECT generos FROM juegos", db_path=db_path)
    generos: set[str] = set()
    for row in rows:
        generos.update(_parse_csv_list(row["generos"]))
    return sorted(generos)


def listar_juegos(
    *,
    genero: str | None = None,
    q: str | None = None,
    usuario_id: int | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Lista los juegos del catálogo con filtro opcional por género y búsqueda por título."""
    rows = query_all("SELECT * FROM juegos ORDER BY id ASC", db_path=db_path)
    promedios = calcular_promedios_items(db_path=db_path)
    interacciones_u = (
        _mapa_interacciones_usuario(usuario_id, db_path=db_path)
        if usuario_id is not None
        else None
    )

    genero_norm = genero.strip().lower() if genero else None
    q_norm = q.strip().lower() if q else None

    resultado: list[dict[str, Any]] = []
    for row in rows:
        generos_list = _parse_csv_list(row["generos"])
        if genero_norm and not any(g.lower() == genero_norm for g in generos_list):
            continue
        if q_norm and q_norm not in row["titulo"].lower() and q_norm not in row["descripcion"].lower():
            continue
        resultado.append(_enriquecer_juego(row, promedios, interacciones_u))
    return resultado


def obtener_juego(
    juego_id: int,
    *,
    usuario_id: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Obtiene el detalle enriquecido de un juego por su ID interno."""
    row = query_one("SELECT * FROM juegos WHERE id = ?", (juego_id,), db_path=db_path)
    if row is None:
        return None
    promedios = calcular_promedios_items(db_path=db_path)
    interacciones_u = (
        _mapa_interacciones_usuario(usuario_id, db_path=db_path)
        if usuario_id is not None
        else None
    )
    return _enriquecer_juego(row, promedios, interacciones_u)


def obtener_usuario(usuario_id: int, *, db_path: str | Path | None = None) -> dict[str, Any] | None:
    """Obtiene el perfil de un usuario por su ID."""
    row = query_one("SELECT * FROM usuarios WHERE id = ?", (usuario_id,), db_path=db_path)
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "nombre": row["nombre"],
        "generos_favoritos": _parse_csv_list(row["generos_favoritos"]),
        "es_simulado": bool(row["es_simulado"]),
    }


def listar_usuarios(
    *,
    es_simulado: bool | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Lista los usuarios de la base, opcionalmente filtrados por tipo (simulado o real)."""
    sql = "SELECT * FROM usuarios"
    params: list[Any] = []
    if es_simulado is not None:
        sql += " WHERE es_simulado = ?"
        params.append(1 if es_simulado else 0)
    sql += " ORDER BY id ASC"

    rows = query_all(sql, params, db_path=db_path)
    return [
        {
            "id": int(row["id"]),
            "nombre": row["nombre"],
            "generos_favoritos": _parse_csv_list(row["generos_favoritos"]),
            "es_simulado": bool(row["es_simulado"]),
        }
        for row in rows
    ]


def crear_usuario(
    nombre: str,
    generos_favoritos: Sequence[str],
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Registra un usuario nuevo (no simulado) con sus géneros favoritos para arranque en frío."""
    nombre_limpio = nombre.strip()
    if not nombre_limpio:
        raise ValueError("El nombre del usuario es obligatorio.")

    generos_limpios = []
    vistos: set[str] = set()
    for g in generos_favoritos:
        g_clean = g.strip()
        if g_clean and g_clean.lower() not in vistos:
            generos_limpios.append(g_clean)
            vistos.add(g_clean.lower())

    if not generos_limpios:
        raise ValueError("Debe seleccionar al menos un género favorito.")

    usuario_id = execute(
        "INSERT INTO usuarios (nombre, generos_favoritos, es_simulado) VALUES (?, ?, 0)",
        (nombre_limpio, ",".join(generos_limpios)),
        db_path=db_path,
    )
    usuario = obtener_usuario(usuario_id, db_path=db_path)
    assert usuario is not None
    return usuario


def registrar_interaccion(
    usuario_id: int,
    juego_id: int,
    tipo: str,
    calificacion: float | None = None,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Registra o actualiza una interacción respetando prioridad explícita > implícita.

    Reglas:
    - `calificar` (1.0 a 5.0): siempre sobrescribe cualquier interacción previa.
    - `ver` (3.0): solo se guarda si el usuario no tenía interacción previa con el juego.
    - `favorito` (4.0) y `comprar` (5.0): nunca sobrescriben un registro `calificar`, ni
      rebajan una interacción implícita de mayor puntaje (ej. `comprar` -> `favorito`).
    """
    tipo_norm = tipo.strip().lower()
    if tipo_norm not in VALID_INTERACTION_TYPES:
        raise ValueError(
            f"Tipo de interacción inválido '{tipo}'. Válidos: {sorted(VALID_INTERACTION_TYPES)}"
        )

    if obtener_usuario(usuario_id, db_path=db_path) is None:
        raise LookupError(f"No existe el usuario con id={usuario_id}.")
    if query_one("SELECT id FROM juegos WHERE id = ?", (juego_id,), db_path=db_path) is None:
        raise LookupError(f"No existe el juego con id={juego_id}.")

    if tipo_norm == "calificar":
        if calificacion is None:
            raise ValueError("La calificación numérica es obligatoria para tipo 'calificar'.")
        valor = float(calificacion)
        if valor < 1.0 or valor > 5.0:
            raise ValueError("La calificación debe estar entre 1.0 y 5.0.")
    else:
        valor = IMPLICIT_RATINGS[tipo_norm]

    existente = query_one(
        """
        SELECT id, calificacion, tipo_interaccion
        FROM interacciones
        WHERE usuario_id = ? AND juego_id = ?
        """,
        (usuario_id, juego_id),
        db_path=db_path,
    )

    if existente is None:
        execute(
            """
            INSERT INTO interacciones (usuario_id, juego_id, calificacion, tipo_interaccion)
            VALUES (?, ?, ?, ?)
            """,
            (usuario_id, juego_id, valor, tipo_norm),
            db_path=db_path,
        )
        return {
            "usuario_id": usuario_id,
            "juego_id": juego_id,
            "calificacion": valor,
            "tipo_interaccion": tipo_norm,
            "actualizado": True,
            "motivo": "Interacción registrada.",
        }

    tipo_actual = existente["tipo_interaccion"]
    cal_actual = float(existente["calificacion"])

    if tipo_norm != "calificar":
        if tipo_actual == "calificar":
            return {
                "usuario_id": usuario_id,
                "juego_id": juego_id,
                "calificacion": cal_actual,
                "tipo_interaccion": tipo_actual,
                "actualizado": False,
                "motivo": "Se conservó la calificación explícita previa del usuario.",
            }
        if tipo_norm == "ver" or valor < cal_actual:
            return {
                "usuario_id": usuario_id,
                "juego_id": juego_id,
                "calificacion": cal_actual,
                "tipo_interaccion": tipo_actual,
                "actualizado": False,
                "motivo": "Se conservó una interacción implícita previa de mayor o igual peso.",
            }

    execute(
        """
        UPDATE interacciones
        SET calificacion = ?, tipo_interaccion = ?, creado_en = CURRENT_TIMESTAMP
        WHERE usuario_id = ? AND juego_id = ?
        """,
        (valor, tipo_norm, usuario_id, juego_id),
        db_path=db_path,
    )
    return {
        "usuario_id": usuario_id,
        "juego_id": juego_id,
        "calificacion": valor,
        "tipo_interaccion": tipo_norm,
        "actualizado": True,
        "motivo": "Interacción actualizada.",
    }


def similitud_coseno_ajustado_pares(
    ratings_u: Mapping[int, float],
    ratings_v: Mapping[int, float],
    promedios_items: Mapping[int, float],
) -> dict[str, Any]:
    """Calcula sim(u, v) restando la media R̄_i de cada ítem en común.

    Fórmula:
        sim(u, v) = sum((R_u,i - R̄_i) * (R_v,i - R̄_i))
                    / (sqrt(sum((R_u,i - R̄_i)^2)) * sqrt(sum((R_v,i - R̄_i)^2)))
    """
    comunes = sorted(set(ratings_u) & set(ratings_v))
    if not comunes:
        return {
            "similitud": 0.0,
            "porcentaje": 0.0,
            "factor_confianza": 0.0,
            "similitud_ponderada": 0.0,
            "juegos_en_comun": 0,
            "numerador": 0.0,
            "norma_u": 0.0,
            "norma_v": 0.0,
            "items_comunes": [],
        }

    numerador = 0.0
    suma_sq_u = 0.0
    suma_sq_v = 0.0
    items_comunes: list[dict[str, Any]] = []

    for item_id in comunes:
        r_u = float(ratings_u[item_id])
        r_v = float(ratings_v[item_id])
        media_i = float(promedios_items[item_id])
        desv_u = r_u - media_i
        desv_v = r_v - media_i

        numerador += desv_u * desv_v
        suma_sq_u += desv_u * desv_u
        suma_sq_v += desv_v * desv_v

        items_comunes.append(
            {
                "juego_id": item_id,
                "calificacion_u": round(r_u, 2),
                "calificacion_v": round(r_v, 2),
                "promedio_item": round(media_i, 4),
                "desviacion_u": round(desv_u, 4),
                "desviacion_v": round(desv_v, 4),
            }
        )

    norma_u = math.sqrt(suma_sq_u)
    norma_v = math.sqrt(suma_sq_v)
    denominador = norma_u * norma_v

    if denominador == 0.0:
        similitud = 0.0
    else:
        similitud = _clamp(numerador / denominador, -1.0, 1.0)

    factor_confianza = min(1.0, len(comunes) / 3.0)
    similitud_ponderada = similitud * factor_confianza

    return {
        "similitud": round(similitud, 6),
        "porcentaje": round(similitud * 100.0, 2),
        "factor_confianza": round(factor_confianza, 4),
        "similitud_ponderada": round(similitud_ponderada, 6),
        "juegos_en_comun": len(comunes),
        "numerador": round(numerador, 6),
        "norma_u": round(norma_u, 6),
        "norma_v": round(norma_v, 6),
        "items_comunes": items_comunes,
    }


def _cargar_matriz_simulados(
    *,
    excluir_usuario_id: int | None = None,
    db_path: str | Path | None = None,
) -> tuple[list[dict[str, Any]], dict[int, dict[int, float]]]:
    simulados = query_all(
        "SELECT id, nombre, generos_favoritos FROM usuarios WHERE es_simulado = 1 ORDER BY id ASC",
        db_path=db_path,
    )
    if excluir_usuario_id is not None:
        simulados = [u for u in simulados if int(u["id"]) != excluir_usuario_id]

    rows = query_all(
        """
        SELECT i.usuario_id, i.juego_id, i.calificacion
        FROM interacciones i
        JOIN usuarios u ON u.id = i.usuario_id
        WHERE u.es_simulado = 1
        """,
        db_path=db_path,
    )
    matriz: dict[int, dict[int, float]] = {int(u["id"]): {} for u in simulados}
    for row in rows:
        uid = int(row["usuario_id"])
        if uid in matriz:
            matriz[uid][int(row["juego_id"])] = float(row["calificacion"])

    return simulados, matriz


def calcular_similitudes(
    usuario_id: int,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Calcula la similitud del coseno ajustado de `usuario_id` frente a los usuarios simulados."""
    if obtener_usuario(usuario_id, db_path=db_path) is None:
        raise LookupError(f"No existe el usuario con id={usuario_id}.")

    promedios_raw = calcular_promedios_items(excluir_usuario_id=usuario_id, db_path=db_path)
    promedios = {jid: info["promedio"] for jid, info in promedios_raw.items()}

    interacciones_u = _mapa_interacciones_usuario(usuario_id, db_path=db_path)
    ratings_u = {jid: info["calificacion"] for jid, info in interacciones_u.items()}

    simulados, matriz_simulados = _cargar_matriz_simulados(
        excluir_usuario_id=usuario_id,
        db_path=db_path,
    )

    resultados: list[dict[str, Any]] = []
    for sim_user in simulados:
        vid = int(sim_user["id"])
        calc = similitud_coseno_ajustado_pares(ratings_u, matriz_simulados.get(vid, {}), promedios)
        resultados.append(
            {
                "usuario_simulado_id": vid,
                "nombre": sim_user["nombre"],
                "generos_favoritos": _parse_csv_list(sim_user["generos_favoritos"]),
                **calc,
            }
        )

    resultados.sort(
        key=lambda x: (
            x["similitud_ponderada"],
            x["juegos_en_comun"],
            x["similitud"],
            x["nombre"],
        ),
        reverse=True,
    )
    return resultados


def _media_amortiguada(ratings: Iterable[float], media_global: float, k: float = 3.0) -> float:
    """Media del usuario encogida hacia la global con k votos ficticios.

    Sin amortiguar, quien pone 1★ a todo tiene desviación 0 y sus notas no aportan señal.
    """
    valores = list(ratings)
    return (sum(valores) + k * media_global) / (len(valores) + k)


def _recomendar_arranque_en_frio(
    usuario: dict[str, Any],
    juegos_candidatos: list[dict[str, Any]],
    limite: int,
) -> list[dict[str, Any]]:
    favoritos = {g.lower() for g in usuario["generos_favoritos"]}

    def score_cold_start(juego: dict[str, Any]) -> tuple[int, float, int]:
        coincidencias = sum(1 for g in juego["generos"] if g.lower() in favoritos)
        return (coincidencias, float(juego["promedio_calificacion"]), int(juego["total_votos"]))

    ordenados = sorted(juegos_candidatos, key=score_cold_start, reverse=True)
    seleccion: list[dict[str, Any]] = []
    for juego in ordenados[:limite]:
        generos_coincidentes = [g for g in juego["generos"] if g.lower() in favoritos]
        motivo = (
            f"Coincide con tus géneros favoritos ({', '.join(generos_coincidentes)})"
            if generos_coincidentes
            else "Mejor calificado del catálogo"
        )
        seleccion.append(
            {
                **juego,
                "puntuacion_predicha": round(float(juego["promedio_calificacion"]), 2),
                "fuente": "arranque_en_frio",
                "motivo": motivo,
            }
        )
    return seleccion


def obtener_recomendaciones(
    usuario_id: int,
    *,
    limite: int = 12,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Genera recomendaciones personalizadas (arranque en frío, coseno ajustado o híbrido)."""
    usuario = obtener_usuario(usuario_id, db_path=db_path)
    if usuario is None:
        raise LookupError(f"No existe el usuario con id={usuario_id}.")

    interacciones_u = _mapa_interacciones_usuario(usuario_id, db_path=db_path)

    todos_juegos = listar_juegos(usuario_id=usuario_id, db_path=db_path)
    candidatos = [j for j in todos_juegos if j["id"] not in interacciones_u]

    if not interacciones_u:
        recs = _recomendar_arranque_en_frio(usuario, candidatos, limite)
        return {
            "usuario": usuario,
            "modo": "arranque_en_frio",
            "total_interacciones": 0,
            "vecinos_positivos": 0,
            "vecinos_negativos": 0,
            "vecinos_usados": 0,
            "recomendaciones": recs,
        }

    # Afinidad usuario-usuario: solo informativa (cabecera y tabla de explicación).
    similitudes = calcular_similitudes(usuario_id, db_path=db_path)
    vecinos = [s for s in similitudes if abs(float(s["similitud_ponderada"])) > 1e-9]
    vecinos_positivos = sum(1 for s in vecinos if float(s["similitud_ponderada"]) > 0)
    vecinos_negativos = sum(1 for s in vecinos if float(s["similitud_ponderada"]) < 0)

    # Predicción ítem-ítem (Sarwar): columnas por juego sobre los usuarios simulados.
    _, matriz_simulados = _cargar_matriz_simulados(excluir_usuario_id=usuario_id, db_path=db_path)
    columnas: dict[int, dict[int, float]] = {}
    for vid, ratings_v in matriz_simulados.items():
        for jid, rating in ratings_v.items():
            columnas.setdefault(jid, {})[vid] = rating
    todas = [r for ratings_v in matriz_simulados.values() for r in ratings_v.values()]
    media_global = sum(todas) / len(todas) if todas else 3.0
    medias_usuario = {
        vid: _media_amortiguada(ratings_v.values(), media_global)
        for vid, ratings_v in matriz_simulados.items()
    }
    ratings_u = {jid: info["calificacion"] for jid, info in interacciones_u.items()}
    media_u = _media_amortiguada(ratings_u.values(), media_global)
    titulos = {j["id"]: j["titulo"] for j in todos_juegos}

    colaborativos: list[dict[str, Any]] = []
    for juego in candidatos:
        jid = juego["id"]
        col_i = columnas.get(jid, {})
        num = 0.0
        den = 0.0
        aportes_positivos: list[tuple[float, str]] = []
        aportes_negativos: list[tuple[float, str]] = []

        for jid_u, rating_u in ratings_u.items():
            sim = similitud_coseno_ajustado_pares(
                col_i, columnas.get(jid_u, {}), medias_usuario
            )["similitud_ponderada"]
            # Solo juegos parecidos: las correlaciones negativas entre juegos, con 1-3 usuarios
            # en común, eran ruido que llenaba el carrusel de juegos ajenos (mismo MAE en LOO).
            if sim <= 1e-9:
                continue
            aporte = sim * (rating_u - media_u)
            num += aporte
            den += abs(sim)
            if aporte > 1e-9:
                aportes_positivos.append((aporte, titulos[jid_u]))
            elif aporte < -1e-9:
                aportes_negativos.append((-aporte, titulos[jid_u]))

        if den > 0.0:
            pred = _clamp(media_u + (num / den), 1.0, 5.0)
            score_ranking = media_u + (num / (den + 0.5))
            aportes_positivos.sort(key=lambda item: item[0], reverse=True)
            aportes_negativos.sort(key=lambda item: item[0], reverse=True)

            motivos: list[str] = []
            if aportes_positivos:
                motivos.append(
                    "Porque valoraste " + ", ".join(t for _, t in aportes_positivos[:2])
                )
            if aportes_negativos:
                motivos.append(
                    "se aleja de " + ", ".join(t for _, t in aportes_negativos[:2])
                )

            colaborativos.append(
                {
                    **juego,
                    "puntuacion_predicha": round(pred, 2),
                    "score_ranking": round(score_ranking, 4),
                    "fuente": "coseno_ajustado",
                    "motivo": " · ".join(motivos) or "Similar a juegos que calificaste",
                }
            )

    colaborativos.sort(
        key=lambda j: (j["score_ranking"], j["puntuacion_predicha"], j["promedio_calificacion"]),
        reverse=True,
    )

    # Predicho bajo tu propia media = juego parecido a lo que no te gustó: se retira del
    # carrusel (y del relleno) en lugar de recomendarlo.
    descartados = {j["id"] for j in colaborativos if j["score_ranking"] < media_u}
    seleccion = [j for j in colaborativos if j["id"] not in descartados][:limite]
    modo = "coseno_ajustado"

    if len(seleccion) < limite:
        ids_ya = {j["id"] for j in seleccion} | descartados
        faltantes = [j for j in candidatos if j["id"] not in ids_ya]
        relleno = _recomendar_arranque_en_frio(usuario, faltantes, limite - len(seleccion))
        if relleno:
            modo = "hibrido" if seleccion or descartados else "arranque_en_frio"
            seleccion.extend(relleno)

    return {
        "usuario": usuario,
        "modo": modo,
        "total_interacciones": len(interacciones_u),
        "vecinos_positivos": vecinos_positivos,
        "vecinos_negativos": vecinos_negativos,
        "vecinos_usados": len(vecinos),
        "recomendaciones": seleccion,
    }


def obtener_explicacion(
    usuario_id: int,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Construye los datos del módulo de explicabilidad matemática para un usuario."""
    usuario = obtener_usuario(usuario_id, db_path=db_path)
    if usuario is None:
        raise LookupError(f"No existe el usuario con id={usuario_id}.")

    promedios_raw = calcular_promedios_items(excluir_usuario_id=usuario_id, db_path=db_path)
    rows = query_all(
        """
        SELECT i.juego_id, j.app_id, j.titulo, j.generos, i.calificacion, i.tipo_interaccion, i.creado_en
        FROM interacciones i
        JOIN juegos j ON j.id = i.juego_id
        WHERE i.usuario_id = ?
        ORDER BY i.creado_en DESC, i.id DESC
        """,
        (usuario_id,),
        db_path=db_path,
    )

    calificaciones_usuario: list[dict[str, Any]] = []
    for row in rows:
        jid = int(row["juego_id"])
        stats = promedios_raw.get(jid, {"promedio": float(row["calificacion"]), "total": 1})
        media_i = float(stats["promedio"])
        cal_u = float(row["calificacion"])
        calificaciones_usuario.append(
            {
                "juego_id": jid,
                "app_id": int(row["app_id"]),
                "titulo": row["titulo"],
                "generos": _parse_csv_list(row["generos"]),
                "calificacion_usuario": round(cal_u, 2),
                "promedio_item": round(media_i, 4),
                "desviacion": round(cal_u - media_i, 4),
                "total_votos": int(stats["total"]),
                "tipo_interaccion": row["tipo_interaccion"],
                "creado_en": row["creado_en"],
            }
        )

    similitudes = calcular_similitudes(usuario_id, db_path=db_path)
    vecinos_positivos = sum(1 for s in similitudes if s["similitud"] > 0)
    vecinos_negativos = sum(1 for s in similitudes if s["similitud"] < 0)
    vecinos_con_evidencia = sum(1 for s in similitudes if s["juegos_en_comun"] > 0)

    return {
        "usuario": usuario,
        "calificaciones_usuario": calificaciones_usuario,
        "similitudes": similitudes,
        "resumen": {
            "total_interacciones": len(calificaciones_usuario),
            "vecinos_positivos": vecinos_positivos,
            "vecinos_negativos": vecinos_negativos,
            "vecinos_con_evidencia": vecinos_con_evidencia,
            "formula": "sim(u, v) = sum((R_u,i - R̄_i)*(R_v,i - R̄_i)) / (sqrt(sum((R_u,i - R̄_i)^2)) * sqrt(sum((R_v,i - R̄_i)^2)))",
            "descripcion": (
                "La tabla compara tus gustos con los 10 arquetipos: cada calificación se centra restándole "
                "el promedio del juego entre los demás usuarios (R̄_i, sin contarte a ti), así se neutraliza "
                "si un juego es muy popular o exigente. Positivo = afín, negativo = opuesto. Las "
                "recomendaciones usan el coseno ajustado ítem-ítem: la similitud entre juegos se calcula "
                "centrando cada nota en la media (amortiguada) de quien la dio, y se predice a partir de "
                "lo que tú calificaste por encima o por debajo de tu propia media."
            ),
        },
    }
