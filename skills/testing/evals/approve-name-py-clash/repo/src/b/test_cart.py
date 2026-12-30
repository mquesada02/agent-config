from b.cart import count


def test_count_returns_the_number_of_items():
    assert count([1, 2]) == 2
