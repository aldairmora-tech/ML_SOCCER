import pytest

from models.metrics import aggregate_metrics, roc_auc


def test_roc_auc_perfect_separation_is_one():
    probs = [0.1, 0.2, 0.8, 0.9]
    outcomes = [False, False, True, True]
    assert roc_auc(probs, outcomes) == pytest.approx(1.0)


def test_roc_auc_perfectly_reversed_is_zero():
    probs = [0.9, 0.8, 0.2, 0.1]
    outcomes = [False, False, True, True]
    assert roc_auc(probs, outcomes) == pytest.approx(0.0)


def test_roc_auc_no_separation_is_one_half():
    probs = [0.5, 0.5, 0.5, 0.5]
    outcomes = [False, True, False, True]
    assert roc_auc(probs, outcomes) == pytest.approx(0.5)


def test_roc_auc_matches_sklearn_on_random_data():
    import random

    from sklearn.metrics import roc_auc_score

    rng = random.Random(7)
    probs = [rng.random() for _ in range(500)]
    outcomes = [rng.random() < p for p in probs]
    # asegurar que hay de las dos clases
    if len(set(outcomes)) == 1:
        outcomes[0] = not outcomes[0]

    ours = roc_auc(probs, outcomes)
    theirs = roc_auc_score(outcomes, probs)
    assert ours == pytest.approx(theirs, abs=1e-9)


def test_roc_auc_handles_ties_correctly_like_sklearn():
    from sklearn.metrics import roc_auc_score

    probs = [0.3, 0.3, 0.3, 0.6, 0.6, 0.9]
    outcomes = [False, True, False, True, False, True]
    ours = roc_auc(probs, outcomes)
    theirs = roc_auc_score(outcomes, probs)
    assert ours == pytest.approx(theirs, abs=1e-9)


def test_roc_auc_raises_when_only_one_class_present():
    with pytest.raises(ValueError):
        roc_auc([0.1, 0.5, 0.9], [True, True, True])
    with pytest.raises(ValueError):
        roc_auc([0.1, 0.5, 0.9], [False, False, False])


def test_roc_auc_raises_on_empty_input():
    with pytest.raises(ValueError):
        roc_auc([], [])


def test_aggregate_metrics_includes_auc_when_both_classes_present():
    probs = [0.1, 0.2, 0.8, 0.9]
    outcomes = [False, False, True, True]
    m = aggregate_metrics(probs, outcomes)
    assert m["auc"] == pytest.approx(1.0)


def test_aggregate_metrics_auc_is_none_when_only_one_class_present():
    probs = [0.1, 0.2, 0.3]
    outcomes = [False, False, False]
    m = aggregate_metrics(probs, outcomes)
    assert m["auc"] is None
