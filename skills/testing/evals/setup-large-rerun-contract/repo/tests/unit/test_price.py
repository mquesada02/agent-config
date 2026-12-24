from app.price import total


def test_adds_the_prices():
    assert total([2, 3]) == 5
