from io import BytesIO
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image
from users.models import User
from .image_validators import validate_upload_image
from .user_security import SafeUserCreateForm, SafeUserEditForm


class PlatformAdminAccountSafetyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(phone_number='09100000011', password='SecureAdmin#241', is_staff=True, gender='male')
        cls.peer = User.objects.create_user(phone_number='09100000012', password='SecurePeer#241', is_staff=True, gender='male')
        cls.member = User.objects.create_user(phone_number='09100000013', password='SecureMember#241', gender='female')

    def test_operator_cannot_grant_platform_admin(self):
        form = SafeUserCreateForm(data={'phone_number': '۰۹۱۰۰۰۰۰۰۱۴', 'gender': 'female', 'password': 'SafeAccount#99321', 'is_staff': 'on', 'is_active': 'on'}, actor=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        member = form.save()
        self.assertFalse(member.is_staff)
        self.assertEqual(member.phone_number, '09100000014')
        self.assertTrue(member.check_password('SafeAccount#99321'))

    def test_operator_cannot_edit_or_reset_or_delete_peer(self):
        self.client.force_login(self.admin)
        form = SafeUserEditForm(data={'full_name': 'changed', 'gender': 'female'}, instance=self.peer, actor=self.admin)
        self.assertFalse(form.is_valid())
        self.client.post(reverse('platform_admin:user_set_password', args=[self.peer.pk]), {'new_password': 'NewSecure#55555'})
        self.client.post(reverse('platform_admin:user_delete', args=[self.peer.pk]))
        self.peer.refresh_from_db()
        self.assertTrue(self.peer.check_password('SecurePeer#241'))

    def test_self_disable_blocked_and_private_cache(self):
        self.client.force_login(self.admin)
        url = reverse('platform_admin:user_detail', args=[self.admin.pk])
        response = self.client.post(url, {'phone_number': self.admin.phone_number, 'gender': 'male'})
        self.assertIn('no-store', response['Cache-Control'])
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_staff)
        self.assertTrue(self.admin.is_active)

    def test_logout_requires_post(self):
        self.client.force_login(self.admin)
        url = reverse('platform_admin:logout')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_invalid_upload_rejected_and_valid_upload_rewound(self):
        with self.assertRaises(ValidationError):
            validate_upload_image(SimpleUploadedFile('fake.png', b'not png', content_type='image/png'))
        buf = BytesIO()
        Image.new('RGB', (32, 32)).save(buf, format='PNG')
        upload = SimpleUploadedFile('valid.png', buf.getvalue(), content_type='image/png')
        self.assertEqual(validate_upload_image(upload).tell(), 0)

    def test_birthdate_legacy_preserved(self):
        from datetime import date
        self.member.birth_date = date(2000, 3, 21)
        self.member.save()
        form = SafeUserEditForm(data={'phone_number': self.member.phone_number, 'gender': 'female', 'is_active': 'on'}, instance=self.member, actor=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().birth_date, date(2000, 3, 21))
