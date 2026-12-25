"""First sign-in steps for gym owners; terms are managed by platform staff."""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import GymOwnerTerms, GymStaffAccess
from .permissions import active_staff_accesses


def current_terms():
    return GymOwnerTerms.objects.order_by('-id').first()


def owner_access(user, gym_id):
    return active_staff_accesses(user).select_related('gym').filter(
        gym_id=gym_id, role='owner',
    ).first()


def stage(access, terms):
    if not terms or not terms.body.strip():
        return 'terms_unavailable'
    if access.accepted_terms_version != terms.version:
        return 'terms'
    if not access.onboarding_password_set_at:
        return 'password'
    if not access.profile_completed_at:
        return 'profile'
    return 'complete'


class OwnerOnboardingView(views.APIView):
    permission_classes = [IsAuthenticated]

    def _access(self, request, gym_id):
        return owner_access(request.user, gym_id)

    def get(self, request, gym_id):
        access = self._access(request, gym_id)
        if not access:
            return Response({'detail': 'دسترسی مالک باشگاه ندارید.'}, status=403)
        terms = current_terms()
        return Response({
            'stage': stage(access, terms),
            'terms': {'version': terms.version, 'body': terms.body} if terms and terms.body.strip() else None,
            'gym_name': access.gym.name,
        })

    def post(self, request, gym_id):
        with transaction.atomic():
            access = active_staff_accesses(request.user).select_for_update().select_related('gym').filter(
                gym_id=gym_id, role='owner',
            ).first()
            if not access:
                return Response({'detail': 'دسترسی مالک باشگاه ندارید.'}, status=403)
            terms = current_terms()
            current = stage(access, terms)
            action = request.data.get('action')
            if action != current:
                return Response({'detail': 'این مرحله در حال حاضر قابل ثبت نیست.'}, status=409)
            if action == 'terms':
                if request.data.get('accepted') is not True or request.data.get('version') != terms.version:
                    return Response({'detail': 'پذیرش نسخهٔ جاری قوانین الزامی است.'}, status=400)
                GymStaffAccess.objects.filter(user=request.user, role='owner', is_active=True).update(
                    accepted_terms_version=terms.version, terms_accepted_at=timezone.now(),
                )
            elif action == 'password':
                new_password = request.data.get('new_password', '')
                if request.user.check_password(new_password):
                    return Response({'new_password': ['رمز جدید باید با رمز فعلی متفاوت باشد.']}, status=400)
                try:
                    validate_password(new_password, request.user)
                except ValidationError as error:
                    return Response({'new_password': error.messages}, status=400)
                request.user.set_password(new_password)
                request.user.save(update_fields=['password'])
                GymStaffAccess.objects.filter(user=request.user, role='owner', is_active=True).update(
                    onboarding_password_set_at=timezone.now(),
                )
            elif action == 'profile':
                from .serializers import GymPanelUpdateSerializer
                serializer = GymPanelUpdateSerializer(access.gym, data=request.data.get('profile', {}), partial=True)
                serializer.is_valid(raise_exception=True)
                profile = serializer.validated_data
                if not (profile.get('phone', access.gym.phone) or '').strip() or not (profile.get('description', access.gym.description) or '').strip():
                    return Response({'detail': 'تلفن و توضیحات باشگاه را تکمیل کنید.'}, status=400)
                serializer.save()
                access.profile_completed_at = timezone.now()
                access.save(update_fields=['profile_completed_at'])
            else:
                return Response({'detail': 'ابتدا قوانین باشگاه را در پنل مدیریت تنظیم کنید.'}, status=409)
        return self.get(request, gym_id)
