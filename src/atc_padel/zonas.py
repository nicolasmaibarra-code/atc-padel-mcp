"""Zonas de búsqueda.

ATC no publica un catálogo de zonas: el buscador del sitio recibe un punto
(geohash de 9 caracteres, resuelto con Google Places) y devuelve los clubes en
un radio de unos 20 km. Cada club trae una «localidad» (``location.zone.name``)
cargada a mano por el propio club, con nombres poco uniformes ("Capital Federal",
"CABA", "GBA Oeste", "Ramos Mejía"...).

Por eso una zona se define acá como:

* ``centros``: puntos desde los que se consulta la API (cubren la zona con el
  radio de ~20 km del buscador).
* ``localidades``: nombres de localidad que pertenecen a la zona. Un club entra
  en la zona si su localidad (normalizada: minúsculas, sin tildes) está en la
  lista.

Las listas se armaron con las localidades que devolvió la API en diciembre de
2026. Si aparece un club con una localidad nueva, la búsqueda la informa como
«localidad no clasificada» para que se pueda agregar acá.
"""

from __future__ import annotations

ZONAS: dict[str, dict] = {
    "GBA Oeste": {
        "centros": {
            "Morón": "69y6f5hdg",
            "Moreno": "69y4yhmsf",
            "González Catán": "69y61mzd2",
            "Caseros": "69y757e3h",
        },
        "localidades": [
            "GBA Oeste", "Morón", "Castelar", "Haedo", "El Palomar", "Villa Sarmiento",
            "Hurlingham", "William C. Morris", "William Morris", "Villa Tesei",
            "Ituzaingó", "Villa Udaondo", "Merlo", "San Antonio de Padua", "Padua",
            "Libertad", "Parque San Martín", "Pontevedra", "Mariano Acosta",
            "Moreno", "Paso del Rey", "La Reja", "Francisco Álvarez", "Trujui",
            "Cuartel V", "General Rodríguez", "Marcos Paz", "La Matanza",
            "San Justo", "Ramos Mejía", "Villa Luzuriaga", "Lomas del Mirador",
            "La Tablada", "Tapiales", "Aldo Bonzi", "Isidro Casanova",
            "Laferrere", "Gregorio de Laferrere", "González Catán",
            "Ciudad Evita", "Rafael Castillo", "Virrey del Pino", "20 de Junio",
            "Villa Madero", "Tres de Febrero", "Ciudadela", "Caseros",
            "Martín Coronado", "Santos Lugares", "Sáenz Peña", "Villa Bosch",
            "Loma Hermosa", "Pablo Podestá", "Churruca", "El Libertador",
            "José Ingenieros", "Ciudad Jardín Lomas del Palomar", "Ciudad Jardín",
            "Villa Raffo", "Once de Septiembre", "Remedios de Escalada de San Martín",
        ],
    },
    "GBA Norte": {
        "centros": {
            "San Isidro": "69y7uhubb",
            "San Miguel": "69y5rzxk4",
            "Tigre": "69yk4vpe7",
            "Pilar": "69y5gme5h",
        },
        "localidades": [
            "GBA Norte", "San Martín", "General San Martín", "Villa Ballester",
            "San Andrés", "Villa Maipú", "Munro", "Vicente López", "Olivos",
            "Florida", "La Lucila", "Carapachay", "Villa Adelina", "Martínez",
            "San Isidro", "Boulogne", "Béccar", "Acassuso", "San Fernando",
            "Victoria", "Virreyes", "Tigre", "Don Torcuato", "Benavídez",
            "General Pacheco", "El Talar", "Nordelta", "Rincón de Milberg",
            "Escobar", "Belén de Escobar", "Garín", "Ingeniero Maschwitz",
            "Maquinista Savio", "Loma Verde", "Pilar", "Del Viso",
            "Manuel Alberti", "Villa Rosa", "Presidente Derqui", "Fátima",
            "San Miguel", "Bella Vista", "Muñiz", "José C. Paz",
            "Malvinas Argentinas", "Los Polvorines", "Grand Bourg",
            "Ingeniero Pablo Nogués", "Tortuguitas", "Villa de Mayo",
            "José León Suárez", "Villa José León Suárez", "Adolfo Sourdeaux",
            "Ingeniero Adolfo Sourdeaux",
        ],
    },
    "GBA Sur": {
        "centros": {
            "Lomas de Zamora": "69y6nrumk",
            "Quilmes": "69yd6rk39",
            "Ezeiza": "69y3sr4hm",
        },
        "localidades": [
            "GBA Sur", "Avellaneda", "Wilde", "Villa Domínico", "Sarandí",
            "Piñeyro", "Gerli", "Valentín Alsina", "Lanús", "Lanús Este",
            "Lanús Oeste", "Remedios de Escalada", "Monte Chingolo", "Banfield",
            "Lomas de Zamora", "Temperley", "Turdera", "Llavallol",
            "Ingeniero Budge", "Villa Fiorito", "Adrogué", "Burzaco",
            "Longchamps", "Glew", "José Mármol", "Rafael Calzada", "Claypole",
            "Alejandro Korn", "San Vicente", "Quilmes", "Bernal", "Ezpeleta",
            "Don Bosco", "Florencio Varela", "Berazategui", "Hudson",
            "Monte Grande", "Canning", "9 de Abril", "Luis Guillón",
            "El Jagüel", "Ezeiza", "Tristán Suárez", "Carlos Spegazzini",
            "San Francisco Solano", "Guernica",
        ],
    },
    "CABA": {
        "centros": {
            "Palermo": "69y7q3r05",
            "Flores": "69y6vwqw5",
        },
        "localidades": [
            "CABA", "Capital Federal", "Ciudad Autónoma de Buenos Aires",
            "Buenos Aires", "Agronomía", "Almagro", "Balvanera", "Barracas",
            "Belgrano", "Boedo", "Caballito", "Chacarita", "Coghlan",
            "Colegiales", "Constitución", "Flores", "Floresta", "La Boca",
            "La Paternal", "Liniers", "Mataderos", "Monte Castro", "Montserrat",
            "Nueva Pompeya", "Núñez", "Palermo", "Parque Avellaneda",
            "Parque Chacabuco", "Parque Chas", "Parque Patricios", "Puerto Madero",
            "Recoleta", "Retiro", "Saavedra", "San Cristóbal", "San Nicolás",
            "San Telmo", "Vélez Sarsfield", "Versalles", "Villa Crespo",
            "Villa del Parque", "Villa Devoto", "Devoto", "Villa General Mitre",
            "Villa Lugano", "Villa Luro", "Villa Ortúzar", "Villa Pueyrredón",
            "Villa Real", "Villa Riachuelo", "Villa Santa Rita", "Villa Soldati",
            "Villa Urquiza",
        ],
    },
}

#: Radio (km) del buscador de ATC alrededor de cada centro, medido empíricamente.
RADIO_BUSCADOR_KM = 20.0
