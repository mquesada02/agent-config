from app.stats import mean


def test_mean_of_two_values():
    assert mean([2, 4]) == 3
