import io
import json
import urllib.error
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts import sms

CFG = dict(SMS_BACKEND="accounts.sms.farazsms_backend", FARAZSMS_API_KEY="K-SECRET", FARAZSMS_PATTERN_CODE="pat1",
           FARAZSMS_LINE_NUMBER="90008361", FARAZSMS_PATTERN_VAR="code", OTP_TEST_PHONES=(), OTP_TEST_CODE="", OTP_DEV_FIXED_CODE="", OTP_DEV_CODE_ALLOWED=False)


class Resp:
    def __init__(self, body, status=200): self._b, self.status = json.dumps(body).encode(), status
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


@override_settings(**CFG)
class FarazSmsTests(TestCase):
    def setUp(self): cache.clear()

    def test_request_shape_and_success(self):
        with mock.patch("urllib.request.urlopen", return_value=Resp({"status": "success", "data": {"id": 7}})) as m:
            sms.send_sms("09121234567", "متن", code="54321")
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "https://api.iranpayamak.com/ws/v1/sms/pattern")
        self.assertEqual(req.get_header("Api-key"), "K-SECRET")
        self.assertEqual(json.loads(req.data), {"code": "pat1", "attributes": {"code": "54321"}, "recipient": "09121234567",
                                                 "line_number": "90008361", "number_format": "english"})

    def test_rejections_raise_and_never_leak_key_or_code(self):
        cases = [Resp({"status": "error"}), Resp({}), Resp({"status": "success"}, status=500)]
        for r in cases:
            with mock.patch("urllib.request.urlopen", return_value=r), self.assertLogs("accounts.sms", "ERROR") as lg:
                with self.assertRaises(RuntimeError):
                    sms.send_sms("09121234567", "متن", code="54321")
            self.assertNotIn("K-SECRET", "".join(lg.output)); self.assertNotIn("54321", "".join(lg.output))
        err = urllib.error.HTTPError("u", 401, "x", {}, io.BytesIO(b'{"message":"bad key"}'))
        with mock.patch("urllib.request.urlopen", side_effect=err), self.assertLogs("accounts.sms", "ERROR"):
            with self.assertRaises(RuntimeError) as cm:
                sms.send_sms("09121234567", "متن", code="54321")
        self.assertIn("401", str(cm.exception))
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError()), self.assertLogs("accounts.sms", "ERROR"):
            with self.assertRaises(RuntimeError):
                sms.send_sms("09121234567", "متن", code="54321")

    def test_missing_config_or_code(self):
        with override_settings(FARAZSMS_PATTERN_CODE=""), self.assertRaises(sms.SMSNotConfigured):
            sms.send_sms("09121234567", "x", code="1")
        with self.assertRaises(sms.SMSNotConfigured):
            sms.send_sms("09121234567", "x")

    def test_otp_send_endpoint_uses_pattern_with_real_code(self):
        with mock.patch("urllib.request.urlopen", return_value=Resp({"status": "success", "data": {"id": 1}})) as m:
            r = APIClient().post("/api/accounts/otp/send/", {"phone_number": "09121234567", "purpose": "register"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        code = json.loads(m.call_args[0][0].data)["attributes"]["code"]
        self.assertRegex(code, r"^\d{5}$")
        self.assertNotIn(code, json.dumps(r.data, default=str))

    def test_gateway_failure_gives_503(self):
        with mock.patch("urllib.request.urlopen", return_value=Resp({"status": "error"})), self.assertLogs("accounts.sms", "ERROR"):
            r = APIClient().post("/api/accounts/otp/send/", {"phone_number": "09121234568", "purpose": "register"}, format="json")
        self.assertEqual(r.status_code, 503)

    def test_reset_purpose_uses_reset_pattern_else_falls_back(self):
        ok = Resp({"status": "success", "data": {"id": 1}})
        with override_settings(FARAZSMS_PATTERN_RESET="pat-reset"), mock.patch("urllib.request.urlopen", return_value=ok) as m:
            sms.send_sms("09121234567", "x", code="54321", purpose="reset_password")
            self.assertEqual(json.loads(m.call_args[0][0].data)["code"], "pat-reset")
            sms.send_sms("09121234567", "x", code="54321", purpose="login")
            self.assertEqual(json.loads(m.call_args[0][0].data)["code"], "pat1")
        with mock.patch("urllib.request.urlopen", return_value=ok) as m:
            sms.send_sms("09121234567", "x", code="54321", purpose="reset_password")
            self.assertEqual(json.loads(m.call_args[0][0].data)["code"], "pat1", "no reset pattern → main pattern")

    def test_forgot_password_endpoint_sends_reset_pattern(self):
        from users.models import User
        User.objects.create_user(phone_number="09121230000", password="StrongPass123", gender="male")
        ok = Resp({"status": "success", "data": {"id": 1}})
        with override_settings(FARAZSMS_PATTERN_RESET="pat-reset"), mock.patch("urllib.request.urlopen", return_value=ok) as m:
            r = APIClient().post("/api/accounts/password/forgot/", {"phone_number": "09121230000"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(json.loads(m.call_args[0][0].data)["code"], "pat-reset")
