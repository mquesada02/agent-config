from pact import Verifier


def test_provider_keeps_the_price_contract():
    verifier = Verifier("price-service")
    verifier.add_transport(url="http://127.0.0.1:8000")
    verifier.add_source("pacts")
    verifier.verify()
