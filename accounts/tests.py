from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status
from users.models import User


class AuthenticationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def test_register_with_phone(self):
        self.client.post(
            "/api/accounts/otp/send/",
            {"phone_number": "09121111111", "purpose": "register"},
            format="json",
        )
        response = self.client.post(
            "/api/accounts/register/",
            {
                "otp_code": "11111",
                "phone_number": "09121111111",
                "full_name": "Test User",
                "birth_date": "1995-05-05",
                "gender": "male",
                "password": "StrongPass123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn("tokens", response.data)
        self.assertIn("access", response.data["tokens"])
        user = User.objects.get(phone_number="09121111111")
        self.assertEqual(user.gender, "male")

    def test_register_requires_gender(self):
        response = self.client.post(
            "/api/accounts/register/",
            {
                "otp_code": "11111",
                "phone_number": "09121111110",
                "password": "StrongPass123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("gender", response.data)

    def test_register_invalid_gender(self):
        response = self.client.post(
            "/api/accounts/register/",
            {
                "otp_code": "11111",
                "phone_number": "09121111109",
                "gender": "other",
                "password": "StrongPass123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_register_requires_identifier(self):
        response = self.client.post(
            "/api/accounts/register/",
            {
                "otp_code": "11111","password": "StrongPass123", "gender": "female", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_register_duplicate_phone(self):
        User.objects.create_user(
            phone_number="09121111112",
            password="StrongPass123",
            gender="male",
        )
        response = self.client.post(
            "/api/accounts/register/",
            {
                "otp_code": "11111",
                "phone_number": "09121111112",
                "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05",
                "password": "StrongPass123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_with_phone(self):
        User.objects.create_user(
            phone_number="09121111113",
            username="user13",
            password="StrongPass123",
            gender="female",
        )
        response = self.client.post(
            "/api/accounts/login/",
            {"username": "09121111113", "password": "StrongPass123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("tokens", response.data)

    def test_login_with_username(self):
        User.objects.create_user(
            phone_number="09121111114",
            username="loginuser",
            password="StrongPass123",
            gender="male",
        )
        response = self.client.post(
            "/api/accounts/login/",
            {"username": "loginuser", "password": "StrongPass123"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_login_invalid_credentials(self):
        User.objects.create_user(
            phone_number="09121111115",
            password="StrongPass123",
            gender="male",
        )
        response = self.client.post(
            "/api/accounts/login/",
            {"username": "09121111115", "password": "wrong"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_profile_requires_auth(self):
        response = self.client.get("/api/accounts/profile/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_profile_and_change_password(self):
        user = User.objects.create_user(
            phone_number="09121111116",
            password="StrongPass123",
            gender="female",
        )
        self.client.force_authenticate(user=user)
        response = self.client.get("/api/accounts/profile/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["phone_number"], "09121111116")
        self.assertEqual(response.data["gender"], "female")

        response = self.client.post(
            "/api/accounts/change-password/",
            {
                "old_password": "StrongPass123",
                "new_password": "NewStrong456",
                "confirm_password": "NewStrong456",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewStrong456"))

    def test_logout_blacklists_token(self):
        user = User.objects.create_user(
            phone_number="09121111117",
            password="StrongPass123",
            gender="male",
        )
        login = self.client.post(
            "/api/accounts/login/",
            {"username": "09121111117", "password": "StrongPass123"},
            format="json",
        )
        refresh = login.data["tokens"]["refresh"]
        access = login.data["tokens"]["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.post(
            "/api/accounts/logout/",
            {"refresh": refresh},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)


from django.test import override_settings as _ovs  # noqa: E402


@_ovs(CORS_ALLOWED_ORIGINS=["https://my.fitopia-app.com"])
class CorsIdempotencyHeaderTests(TestCase):
    def test_unknown_origin_gets_no_cors_grant(self):
        import django.test

        r = django.test.Client().options("/api/subscriptions/purchase/", HTTP_ORIGIN="https://evil.example",
                                          HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
        self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"))

    def test_preflight_allows_idempotency_key(self):
        import django.test

        c = django.test.Client()
        r = c.options(
            "/api/subscriptions/purchase/",
            HTTP_ORIGIN="https://my.fitopia-app.com",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,idempotency-key,authorization",
        )
        self.assertIn(r.status_code, (200, 204))
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), "https://my.fitopia-app.com")
        self.assertIn("idempotency-key", r.headers.get("Access-Control-Allow-Headers", "").lower())
