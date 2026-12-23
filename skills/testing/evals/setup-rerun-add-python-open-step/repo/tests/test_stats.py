from app.stats import mean


def test_mean():
    assert mean([2, 4]) == 3
