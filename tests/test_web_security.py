import base64
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from web_security import SlidingWindowLimiter, valid_basic_auth, validate_access_password


class WebSecurityTests(unittest.TestCase):
    def test_production_requires_a_long_demo_password(self):
        with self.assertRaisesRegex(RuntimeError, "at least 16"):
            validate_access_password("production", "short")
        validate_access_password("production", "long-enough-demo-password")
        validate_access_password("development", "")

    def test_basic_auth_checks_password_without_requiring_a_fixed_username(self):
        header = "Basic " + base64.b64encode(b"demo:long-secret-password").decode("ascii")
        self.assertTrue(valid_basic_auth(header, "long-secret-password"))
        self.assertFalse(valid_basic_auth(header, "different-password"))
        self.assertFalse(valid_basic_auth("Bearer long-secret-password", "long-secret-password"))
        self.assertFalse(valid_basic_auth("Basic !!!", "long-secret-password"))

    def test_basic_auth_accepts_utf8_credentials(self):
        password = "演示访问密码"
        header = "Basic " + base64.b64encode(f"demo:{password}".encode("utf-8")).decode("ascii")
        self.assertTrue(valid_basic_auth(header, password))
        self.assertFalse(valid_basic_auth(header, "其他密码"))

    def test_sliding_window_allows_a_request_after_old_entries_expire(self):
        limiter = SlidingWindowLimiter(limit=2, window_seconds=10)
        self.assertTrue(limiter.allow("client", now=0))
        self.assertTrue(limiter.allow("client", now=5))
        self.assertFalse(limiter.allow("client", now=9))
        self.assertTrue(limiter.allow("client", now=10))

    def test_client_cache_is_bounded(self):
        limiter = SlidingWindowLimiter(limit=2, window_seconds=10, max_clients=1)
        self.assertTrue(limiter.allow("first", now=0))
        self.assertFalse(limiter.allow("second", now=1))
        self.assertTrue(limiter.allow("second", now=11))


if __name__ == "__main__":
    unittest.main()
