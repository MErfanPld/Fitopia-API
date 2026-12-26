import json
from cryptography.fernet import InvalidToken
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_post_parameters
from django.utils.decorators import method_decorator
from rest_framework import serializers,views
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied,ValidationError
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema
from gym.models import Gym,GymBankAccount,GymPayout
from gym.payouts import cipher,valid_card,valid_iban,account_details,bank_ready,scheduled_day,receipt_response
from .permissions import get_staff_access

def is_owner(user,gym_id):
    access=get_staff_access(user,gym_id)
    return bool(access and access.role=="owner")

def owner_gym(request,gym_id):
    if not is_owner(request.user,gym_id):raise PermissionDenied("فقط مالک باشگاه دسترسی دارد.")
    return get_object_or_404(Gym,pk=gym_id)

class BankInput(serializers.Serializer):
    card=serializers.CharField(max_length=32,write_only=True)
    iban=serializers.CharField(max_length=48,write_only=True)
    def validate_card(self,value):
        try:return valid_card(value)
        except DjangoValidationError as exc:raise serializers.ValidationError(exc.messages[0])
    def validate_iban(self,value):
        try:return valid_iban(value)
        except DjangoValidationError as exc:raise serializers.ValidationError(exc.messages[0])

class BankState(serializers.Serializer):
    configured=serializers.BooleanField()
    card_last4=serializers.CharField()
    iban_last4=serializers.CharField()
    payout_weekday=serializers.IntegerField()

def bank_state(gym):
    try:details=account_details(gym)
    except (InvalidToken,ValueError,TypeError):details={}
    return {'configured':bank_ready(details),'card_last4':details.get("card","")[-4:],
            'iban_last4':details.get("iban","")[-4:],'payout_weekday':scheduled_day(gym)}

@method_decorator(sensitive_post_parameters("card","iban"),name="dispatch")
class OwnerPayoutBankView(views.APIView):
    permission_classes=[IsAuthenticated]
    @extend_schema(responses=BankState)
    def get(self,request,gym_id):
        return Response(bank_state(owner_gym(request,gym_id)),headers={"Cache-Control":"private, no-store"})
    @extend_schema(request=BankInput,responses=BankState)
    @transaction.atomic
    def put(self,request,gym_id):
        gym=owner_gym(request,gym_id)
        gym=Gym.objects.select_for_update().get(pk=gym.pk)
        if not is_owner(request.user,gym_id):raise PermissionDenied()
        s=BankInput(data=request.data);s.is_valid(raise_exception=True)
        GymBankAccount.objects.update_or_create(gym=gym,defaults={"encrypted_details":cipher(gym.pk).encrypt(json.dumps(s.validated_data).encode())})
        return Response(bank_state(gym),headers={"Cache-Control":"private, no-store"})

class OwnerPayoutReceiptView(views.APIView):
    permission_classes=[IsAuthenticated]
    @extend_schema(responses={(200,"image/jpeg"):bytes})
    def get(self,request,gym_id,payout_id):
        owner_gym(request,gym_id)
        return receipt_response(get_object_or_404(GymPayout,gym_id=gym_id,pk=payout_id))
