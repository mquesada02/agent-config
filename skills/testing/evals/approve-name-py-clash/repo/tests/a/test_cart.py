from a.cart import total


def test_total_adds_the_prices():
    assert total([1, 2]) == 3
