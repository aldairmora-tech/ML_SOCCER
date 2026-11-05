from scripts.predict_per_league import LEAGUE_REGISTRY, SYNC_ONLY_LEAGUE_IDS, SYNCED_LEAGUE_IDS

CHAMPIONS = 2


def test_champions_is_synced():
    assert CHAMPIONS in SYNCED_LEAGUE_IDS
    assert set(LEAGUE_REGISTRY) <= set(SYNCED_LEAGUE_IDS)


def test_sync_only_leagues_get_no_domestic_models_or_picks():
    # generate_picks_per_league y generate_full_predictions iteran LEAGUE_REGISTRY.
    assert not set(SYNC_ONLY_LEAGUE_IDS) & set(LEAGUE_REGISTRY)
