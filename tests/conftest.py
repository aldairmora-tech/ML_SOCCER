# Estos tests importan modulos de scripts/ que no existen en este repo
# (ni rastro de ellos en ninguna maquina a fecha 2026-10-31). No se sabe si
# viven en otro pipeline (ej. "footyml") o se perdieron. Se ignoran en la
# coleccion para que pytest no truene; si aparecen los scripts, borrar esto.
collect_ignore = [
    "test_phase2_bulk_ingest.py",
    "test_phase3_dedup_events_table.py",
    "test_prediction_archive_settlement.py",
    "test_refresh_public_site.py",
    "test_watch_confirmed_lineups.py",
    # Estos necesitan reports/66_expansion_decision.json, que a su vez se
    # regenera con scripts/reaudit66_expansion_leagues_eval.py -- ese script
    # tampoco existe en este repo. Pendiente hasta tener datos + ese script.
    "test_generate_picks_bookmaker_hygiene.py",
    "test_league_config.py",
    "test_picks_correlation.py",
    "test_shared_odds_reader_usage.py",
]
