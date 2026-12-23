use demo::add;

#[test]
fn adds_two_numbers() {
    assert_eq!(add(2, 3), 5);
}

#[test]
#[ignore = "needs more than one minute"]
fn adds_large_numbers() {
    assert_eq!(add(1_000_000, 2_000_000), 3_000_000);
}
