from pathlib import Path

from ingest.cache import cache_path, read_cache, write_cache


def test_write_then_read_cache_roundtrip(tmp_path: Path):
    data = {"data": [{"id": 1}]}
    write_cache(tmp_path, "fixtures", {"include": "scores"}, "https://api.example/fixtures", data)
    result = read_cache(tmp_path, "fixtures", {"include": "scores"})
    assert result == data


def test_read_cache_missing_returns_none(tmp_path: Path):
    assert read_cache(tmp_path, "fixtures", {"id": 1}) is None


def test_cache_path_is_stable_regardless_of_param_order(tmp_path: Path):
    path_a = cache_path(tmp_path, "fixtures", {"a": 1, "b": 2})
    path_b = cache_path(tmp_path, "fixtures", {"b": 2, "a": 1})
    assert path_a == path_b


def test_cache_path_differs_for_different_endpoints(tmp_path: Path):
    path_fixtures = cache_path(tmp_path, "fixtures", {"a": 1})
    path_teams = cache_path(tmp_path, "teams", {"a": 1})
    assert path_fixtures != path_teams


def test_read_cache_treats_corrupted_gzip_as_miss_and_deletes_it(tmp_path: Path):
    # Regresion: un proceso matado a mitad de escritura dejaba un .json.gz
    # truncado que rompia con EOFError en cada lectura futura, sin que
    # ningun reintento pudiera arreglarlo solo.
    path = cache_path(tmp_path, "fixtures", {"id": 1})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x1f\x8b\x08\x00garbage-not-a-full-gzip-stream")

    result = read_cache(tmp_path, "fixtures", {"id": 1})

    assert result is None
    assert not path.exists()


def test_write_cache_leaves_no_temp_files_behind(tmp_path: Path):
    write_cache(tmp_path, "fixtures", {"id": 1}, "https://api.example/fixtures/1", {"data": {"id": 1}})
    leftover_tmp_files = list(tmp_path.rglob("*.tmp"))
    assert leftover_tmp_files == []
