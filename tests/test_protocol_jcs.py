import unittest

from community.protocol import canonical_json


class CanonicalJsonTests(unittest.TestCase):
    def test_rfc8785_matches_ecmascript_number_and_key_formatting(self):
        value = {
            "z": 10.0,
            "a": "café",
            "nested": {"y": 1e-7, "x": 1e21},
            "arr": [True, None, -0.0],
        }
        self.assertEqual(
            canonical_json(value),
            '{"a":"café","arr":[true,null,0],"nested":{"x":1e+21,"y":1e-7},"z":10}'.encode("utf-8"),
        )

    def test_non_finite_numbers_are_rejected(self):
        with self.assertRaises(Exception):
            canonical_json({"not_finite": float("nan")})


if __name__ == "__main__":
    unittest.main()
