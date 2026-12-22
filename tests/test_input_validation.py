"""Input and frozen-reference behavior tests for Phase 10."""
from __future__ import annotations

import unittest
from app.validation import RequestValidationError, validate_payload


class ValidationTests(unittest.TestCase):
    def test_valid_two_medicines(self): self.assertEqual(len(validate_payload({"medicines":["A","B"]}).medicines),2)
    def test_valid_three_medicines(self): self.assertEqual(len(validate_payload({"medicines":["A","B","C"]}).medicines),3)
    def test_valid_four_medicines(self): self.assertEqual(len(validate_payload({"medicines":["A","B","C","D"]}).medicines),4)
    def test_valid_five_medicines(self): self.assertEqual(len(validate_payload({"medicines":["A","B","C","D","E"]}).medicines),5)
    def test_zero_medicines(self): self.assertCode({"medicines":[]},"INPUT_COUNT_MUST_BE_2_TO_5")
    def test_one_medicine(self): self.assertCode({"medicines":["A"]},"INPUT_COUNT_MUST_BE_2_TO_5")
    def test_six_medicines(self): self.assertCode({"medicines":["A","B","C","D","E","F"]},"INPUT_COUNT_MUST_BE_2_TO_5")
    def test_empty_string(self): self.assertCode({"medicines":["A"," "]},"EMPTY_MEDICINE_NAME")
    def test_unsupported_type(self): self.assertCode({"medicines":["A",2]},"UNSUPPORTED_INPUT_TYPE")
    def test_malformed_request_type(self): self.assertCode(["A","B"],"MALFORMED_REQUEST")
    def test_duplicate_string(self): self.assertCode({"medicines":[" Aspirin ","aspirin"]},"DUPLICATE_INPUT_NAME")

    def assertCode(self,payload,code):
        with self.assertRaises(RequestValidationError) as err: validate_payload(payload)
        self.assertEqual(err.exception.code,code)


if __name__=="__main__": unittest.main()
