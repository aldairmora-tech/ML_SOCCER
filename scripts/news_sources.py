"""Diarios deportivos por pais (clave = `leagues.country` de la base) para la
capa cualitativa de las voletas. Se consultan gratis via Google News RSS
(scripts/fetch_team_news.py) restringiendo la busqueda con `site:`.

`hl`/`gl` = idioma/pais de Google News. `keywords` = palabras que marcan una
noticia como relevante para la apuesta (bajas, alineacion, sanciones...).
Editar libremente: agregar/quitar dominios no requiere tocar codigo.
"""

KEYWORDS_ES = ["lesion", "lesión", "baja", "bajas", "alineación", "alineacion", "once", "convocados", "convocatoria",
               "sancionado", "suspendido", "duda", "descartado", "titular", "rotación", "rotaciones", "vuelve", "regresa", "técnico", "entrenador", "dt "]
KEYWORDS_EN = ["injury", "injured", "ruled out", "doubt", "lineup", "line-up", "team news", "suspended", "suspension",
               "squad", "returns", "fitness", "rotation", "manager", "head coach", "sacked"]
KEYWORDS_PT = ["lesão", "lesao", "desfalque", "escalação", "escalacao", "suspenso", "dúvida", "duvida", "relacionados", "técnico", "treinador", "poupado"]
KEYWORDS_IT = ["infortunio", "infortunato", "formazione", "probabili formazioni", "squalificato", "squalifica", "convocati", "allenatore", "indisponibili"]
KEYWORDS_DE = ["verletzt", "verletzung", "aufstellung", "gesperrt", "sperre", "ausfall", "kader", "trainer", "fraglich"]
KEYWORDS_FR = ["blessure", "blessé", "composition", "suspendu", "suspension", "absent", "groupe", "entraîneur", "incertain"]
KEYWORDS_NL = ["blessure", "geblesseerd", "opstelling", "geschorst", "schorsing", "selectie", "trainer", "twijfelgeval"]
KEYWORDS_NORDIC = ["skade", "skadet", "startoppstilling", "karantene", "tropp", "trener",  # NO/DK
                   "skada", "skadad", "startelva", "avstängd", "tränare",  # SE
                   "loukkaantui", "loukkaantuminen", "kokoonpano", "valmentaja",  # FI
                   "meiðsli", "byrjunarlið", "leikbann", "þjálfari"]  # IS

NEWS_SOURCES: dict[str, dict] = {
    "Spain": {"hl": "es", "gl": "ES", "sites": ["marca.com", "as.com", "mundodeportivo.com", "sport.es", "relevo.com"], "keywords": KEYWORDS_ES},
    "England": {"hl": "en-GB", "gl": "GB", "sites": ["bbc.co.uk", "skysports.com", "theguardian.com", "independent.co.uk", "football.london"], "keywords": KEYWORDS_EN},
    "Italy": {"hl": "it", "gl": "IT", "sites": ["gazzetta.it", "corrieredellosport.it", "tuttosport.com", "football-italia.net"], "keywords": KEYWORDS_IT},
    "Germany": {"hl": "de", "gl": "DE", "sites": ["kicker.de", "bild.de", "sport1.de", "transfermarkt.de"], "keywords": KEYWORDS_DE},
    "France": {"hl": "fr", "gl": "FR", "sites": ["lequipe.fr", "footmercato.net", "rmcsport.bfmtv.com", "maxifoot.fr"], "keywords": KEYWORDS_FR},
    "Netherlands": {"hl": "nl", "gl": "NL", "sites": ["vi.nl", "ad.nl", "nos.nl", "telegraaf.nl"], "keywords": KEYWORDS_NL},
    "Portugal": {"hl": "pt-PT", "gl": "PT", "sites": ["record.pt", "ojogo.pt", "abola.pt", "maisfutebol.iol.pt"], "keywords": KEYWORDS_PT},
    "Belgium": {"hl": "nl", "gl": "BE", "sites": ["hln.be", "sporza.be", "dh.be", "walfoot.be", "voetbalkrant.com"], "keywords": KEYWORDS_NL + KEYWORDS_FR},
    "Denmark": {"hl": "da", "gl": "DK", "sites": ["bold.dk", "tipsbladet.dk", "bt.dk", "ekstrabladet.dk"], "keywords": KEYWORDS_NORDIC},
    "Finland": {"hl": "fi", "gl": "FI", "sites": ["yle.fi", "iltalehti.fi", "is.fi", "veikkausliiga.com"], "keywords": KEYWORDS_NORDIC},
    "Iceland": {"hl": "is", "gl": "IS", "sites": ["fotbolti.net", "mbl.is", "visir.is"], "keywords": KEYWORDS_NORDIC},
    "Norway": {"hl": "no", "gl": "NO", "sites": ["vg.no", "nrk.no", "tv2.no", "dagbladet.no"], "keywords": KEYWORDS_NORDIC},
    "Sweden": {"hl": "sv", "gl": "SE", "sites": ["fotbollskanalen.se", "expressen.se", "aftonbladet.se", "fotbolldirekt.se"], "keywords": KEYWORDS_NORDIC},
    "Argentina": {"hl": "es-419", "gl": "AR", "sites": ["ole.com.ar", "tycsports.com", "lanacion.com.ar", "infobae.com"], "keywords": KEYWORDS_ES},
    "Brazil": {"hl": "pt-BR", "gl": "BR", "sites": ["ge.globo.com", "lance.com.br", "uol.com.br", "gazetaesportiva.com"], "keywords": KEYWORDS_PT},
    "Chile": {"hl": "es-419", "gl": "CL", "sites": ["alairelibre.cl", "latercera.com", "redgol.cl", "dalealbo.cl"], "keywords": KEYWORDS_ES},
    "Colombia": {"hl": "es-419", "gl": "CO", "sites": ["futbolred.com", "eltiempo.com", "elcolombiano.com", "antena2.com"], "keywords": KEYWORDS_ES},
    "Mexico": {"hl": "es-419", "gl": "MX", "sites": ["record.com.mx", "mediotiempo.com", "espn.com.mx", "eluniversal.com.mx"], "keywords": KEYWORDS_ES},
    "Peru": {"hl": "es-419", "gl": "PE", "sites": ["depor.com", "libero.pe", "rpp.pe", "infobae.com"], "keywords": KEYWORDS_ES},
    "Uruguay": {"hl": "es-419", "gl": "UY", "sites": ["ovaciondigital.com.uy", "tenfield.com.uy", "elobservador.com.uy", "montevideo.com.uy"], "keywords": KEYWORDS_ES},
    "United States": {"hl": "en-US", "gl": "US", "sites": ["mlssoccer.com", "espn.com", "theathletic.com", "si.com"], "keywords": KEYWORDS_EN},
    "Saudi Arabia": {"hl": "en-US", "gl": "US", "sites": ["arabnews.com", "saudigazette.com.sa", "goal.com", "spl.com.sa"], "keywords": KEYWORDS_EN},
    "Japan": {"hl": "en-US", "gl": "US", "sites": ["japantimes.co.jp", "football-zone.net", "goal.com", "jleague.co"], "keywords": KEYWORDS_EN},
    "China": {"hl": "en-US", "gl": "US", "sites": ["globaltimes.cn", "scmp.com", "goal.com"], "keywords": KEYWORDS_EN},
    "South Korea": {"hl": "en-US", "gl": "US", "sites": ["koreaherald.com", "en.yna.co.kr", "koreajoongangdaily.joins.com", "kleague.com"], "keywords": KEYWORDS_EN},
}

# Nombre de la base -> nombre como lo escribe la prensa local (solo cuando difieren mucho).
TEAM_ALIASES: dict[str, str] = {
    "Internazionale": "Inter",
    "Paris Saint Germain": "PSG",
    "Wolverhampton Wanderers": "Wolves",
    "Brighton & Hove Albion": "Brighton",
    "Tottenham Hotspur": "Tottenham",
    "Manchester United": "Man United",
    "Atlético Madrid": "Atlético",
    "Athletic Club": "Athletic",
    "Borussia Mönchengladbach": "Gladbach",
}
