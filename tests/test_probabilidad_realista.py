from scripts.probabilidad_realista import probabilidad_realista

PERFIL = {"coeficientes_c4": {"goles_under": {"intercepto": 0.0, "modelo": 0.0, "mercado": 1.0}}}


def test_sin_mercado_no_inventa():
    assert probabilidad_realista("goals_total", "under", 0.7, None, PERFIL) is None


def test_usa_coeficientes_de_la_familia():
    assert abs(probabilidad_realista("goals_total", "under", 0.9, 0.6, PERFIL) - 0.6) < 1e-3


def test_mercado_sin_coeficientes_usa_mezcla():
    assert probabilidad_realista("dc", "1X", 0.8, 0.6, PERFIL) == 0.65
