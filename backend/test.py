import sys
sys.path.insert(0, "backend")

import recomendador

# 1. Crear un usuario nuevo (arranque en frío)
# usuario = recomendador.crear_usuario("Evaluador", ["RPG", "Aventura"])

usuario = { "id": 11 }
# 2. Ver recomendaciones iniciales (modo: arranque_en_frio)
recs_iniciales = recomendador.obtener_recomendaciones(usuario["id"], limite=5)
print("Modo inicial:", recs_iniciales["modo"])
for j in recs_iniciales["recomendaciones"]:
    print("-", j['id'], j["titulo"], j["puntuacion_predicha"], j["motivo"])

def get_name(juegos, catalogo):
    print(juegos[catalogo[292030]]['titulo'])
    print(juegos[catalogo[1245620]])
    print(juegos[catalogo[1086940]])
    print(juegos[catalogo[730]])
# 3. Registrar interacciones / calificaciones
catalogo = {j["app_id"]: j["id"] for j in recomendador.listar_juegos()}
get_name(recomendador.listar_juegos(), catalogo)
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

