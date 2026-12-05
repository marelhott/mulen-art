import unittest
from datetime import datetime, timezone

from app_runtime.nano_web_api import (
    hash_pin,
    is_owned_key,
    pin_matches,
    presign_object,
    read_claims,
    sign_token,
    validate_index,
)


class NanoWebApiTests(unittest.TestCase):
    def test_token_roundtrip(self):
        tok = sign_token("secret-xyz", now_ms=1000, ttl_ms=None, claims={"uid": "owner", "ver": 2})
        claims = read_claims("secret-xyz", tok["token"], now_ms=2000)
        self.assertIsNotNone(claims)
        self.assertEqual(claims["uid"], "owner")
        self.assertEqual(claims["ver"], 2)
        self.assertIsNone(read_claims("wrong-secret", tok["token"], now_ms=2000))

    def test_scrypt_pin_matches(self):
        stored = hash_pin("123456", salt="00112233445566778899aabbccddeeff")
        self.assertTrue(pin_matches("123456", stored))
        self.assertFalse(pin_matches("654321", stored))

    def test_presign_object_sigv4(self):
        url = presign_object(
            method="GET",
            account_id="acc123",
            bucket="mulen-nano",
            key="index.json",
            access_key_id="AKIA",
            secret_access_key="SECRET",
            expires=60,
            now=datetime(2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc),
        )
        self.assertIn("https://acc123.r2.cloudflarestorage.com/mulen-nano/index.json?", url)
        self.assertIn("X-Amz-Algorithm=AWS4-HMAC-SHA256", url)
        self.assertIn("X-Amz-Signature=", url)

    def test_index_validation_and_owned_keys(self):
        valid_key = "items/12345678-1234-1234-1234-123456789abc.png"
        self.assertTrue(is_owned_key(valid_key, ""))
        self.assertFalse(is_owned_key("u/u0123456789ab/" + valid_key, ""))
        self.assertIsNone(validate_index({"version": 1, "rev": 1, "folders": [], "items": [{"id": "1", "itemKey": valid_key}]}, ""))
        self.assertIsNotNone(validate_index({"version": 2, "rev": 0, "folders": [], "items": []}, ""))


if __name__ == "__main__":
    unittest.main()
