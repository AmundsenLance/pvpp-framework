"""Receipts. In this Beta the connector asserts that the effect happened (the downstream tool returned success) and signs the receipt
with the public FIXTURE provider key. That is not an independent effect gateway: it is the connector vouching for itself."""


def fixture_signer():
    from pvpp_governor_service import _fixture as F
    return F.PROV


def receipt(signer, provider_id, admission_id, record_id, effect_sha256):
    return signer.sign({"provider_id": provider_id, "admission_id": admission_id, "record_id": record_id,
                        "effect_sha256": effect_sha256, "status": "EFFECT"})
