from app.stats import mean


def test_mean_of_one_value():
    assert mean([5]) == 5
