from core.pagination import OptionalPageNumberPagination
from django.db import transaction
from django.db.models import Sum, Q, Count
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import generics, status, views
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from drf_spectacular.utils import extend_schema

from gym.models import Gym, Sport
from .finance import payment_queryset
from .models import (
    GymOffering, Course, CourseEnrollment, GymCustomer, SingleSessionPurchase,
    GymStaffAccess, StaffPermission, GymVisit, FinanceTransaction,
    CustomerPayment, CustomerPaymentInstallment, Refund, AuditLog,
)
from .permissions import IsUnscopedGymStaff, IsGymStaff, has_gym_access, user_has_perm, get_staff_access
from .management_serializers import (
    GymOfferingSerializer, CourseSerializer, CourseEnrollmentSerializer,
    GymCustomerExpandedSerializer, SingleSessionSerializer, StaffAccessSerializer,
    StaffPermissionAssignSerializer, CheckInSerializer, CheckOutSerializer,
    GymVisitSerializer, FinanceTransactionSerializer, CustomerPaymentSerializer,
    RefundSerializer, CustomerInstallmentSerializer, AuditLogSerializer,
)


def _gym_or_403(user, gym_id):
    if not has_gym_access(user, gym_id):
        raise PermissionDenied("شما به این باشگاه دسترسی ندارید.")
    return get_object_or_404(Gym, id=gym_id)


def _require_perm(user, gym_id, code):
    if not user_has_perm(user, gym_id, code):
        raise PermissionDenied("مجوز کافی ندارید.")


def _audit(user, gym, action, obj=None, metadata=None):
    AuditLog.objects.create(
        gym=gym,
        user=user,
        action=action,
        object_type=obj.__class__.__name__ if obj else "",
        object_id=str(getattr(obj, "pk", "")) if obj else "",
        metadata=metadata or {},
    )


def _employee_actor(request, gym_id):
    """Lock a tenant-wide row before checking permissions and modifying a grant."""
    _require_perm(request.user, gym_id, "employee.manage")
    gym = get_object_or_404(Gym.objects.select_for_update(), pk=gym_id)
    _require_perm(request.user, gym_id, "employee.manage")
    return gym, get_staff_access(request.user, gym_id)


def _guard_employee_change(actor, target_access=None, new_role=None, requested_codes=None):
    """A delegate may not create or alter grants it could not exercise itself."""
    from .permissions import ROLE_DEFAULTS, effective_permission_codes, inherits_role_defaults

    if target_access and target_access.user_id == actor.user_id:
        raise PermissionDenied("نمی‌توانید دسترسی خودتان را تغییر دهید.")
    if actor.role == "owner":
        return
    if new_role == "owner" or (target_access and target_access.role == "owner"):
        raise PermissionDenied("فقط مالک می‌تواند دسترسی مالک را تغییر دهد.")
    allowed = effective_permission_codes(actor)
    if target_access and not effective_permission_codes(target_access) <= allowed:
        raise PermissionDenied("امکان تغییر دسترسی کارمند با مجوز بالاتر وجود ندارد.")
    if requested_codes is None and new_role is not None:
        requested_codes = (
            ROLE_DEFAULTS.get(new_role, set())
            if not target_access or inherits_role_defaults(target_access)
            else effective_permission_codes(target_access)
        )
    if requested_codes is not None and not set(requested_codes) <= allowed:
        raise PermissionDenied("نمی‌توانید مجوزی بیشتر از دسترسی خودتان اعطا کنید.")


@extend_schema(tags=["gym-mgmt-employees"])
class EmployeeListCreateView(generics.ListCreateAPIView):
    serializer_class = StaffAccessSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        _require_perm(self.request.user, gym_id, "employee.view")
        return GymStaffAccess.objects.filter(gym_id=gym_id).select_related("user","gym","permission_team").prefetch_related("permissions","sport_units")

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        self._employee_gym, self._employee_actor = _employee_actor(request, self.kwargs["gym_id"])
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        from django.db import IntegrityError
        from .permission_teams import assignment_codes, gym_owner_setup_in_progress
        gym, actor = self._employee_gym, self._employee_actor
        data=serializer.validated_data
        mode=data.get("permission_mode")
        if mode=="team" and actor.role!="owner":
            raise PermissionDenied("تخصیص گروه مجوزها فقط توسط مالک انجام می‌شود.")
        requested=assignment_codes(data["role"],mode,data.get("custom_permission_codes",[]),getattr(serializer,"selected_team",None)) if mode else None
        _guard_employee_change(actor,new_role=data["role"],requested_codes=requested)
        if "sport_unit_ids" in serializer.validated_data and actor.role != "owner":
            raise PermissionDenied("تخصیص واحد ورزشی فقط توسط مالک انجام می‌شود.")
        existing_user = serializer.validated_data.get("user")
        if existing_user and GymStaffAccess.objects.filter(gym=gym, user=existing_user).exists():
            raise ValidationError({"user": "این کاربر قبلاً برای این باشگاه ثبت شده است."})
        try:
            with transaction.atomic():
                access = serializer.save(gym=gym)
                # The onboarding schema is added in its own additive
                # migration. New staff with staged assignments must never
                # fall back to broad legacy access before approval.
                if (hasattr(access,"onboarding_unit_scope") and access.role!="owner"
                    and gym_owner_setup_in_progress(gym)):
                    access.onboarding_unit_scope=True
                    access.save(update_fields=["onboarding_unit_scope"])
                user = access.user
                if not user.is_staff_user:
                    user.is_staff_user = True
                    user.save(update_fields=["is_staff_user"])
                _audit(self.request.user, gym, "employee.create", access,
                       {"permission_team_id":access.permission_team_id,"codes":list(access.permissions.values_list("code",flat=True))})
        except IntegrityError:
            raise ValidationError({"user": "حساب کاربری یا دسترسی قبلاً ثبت شده است."})


@extend_schema(tags=["gym-mgmt-employees"])
class EmployeeDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = StaffAccessSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        if self.request.method in ("GET", "HEAD"):
            _require_perm(self.request.user, gym_id, "employee.view")
        return GymStaffAccess.objects.filter(gym_id=gym_id).select_related("user","gym","permission_team").prefetch_related("permissions","sport_units")

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        self._employee_gym, self._employee_actor = _employee_actor(request, self.kwargs["gym_id"])
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        from .permission_teams import assignment_codes
        actor=self._employee_actor
        data=serializer.validated_data
        mode=data.get("permission_mode")
        if mode and actor.role!="owner" and (mode=="team" or serializer.instance.permission_team_id):
            raise PermissionDenied("تغییر گروه مجوزها فقط توسط مالک انجام می‌شود.")
        requested=assignment_codes(data.get("role",serializer.instance.role),mode,data.get("custom_permission_codes",[]),
                                   getattr(serializer,"selected_team",None)) if mode else None
        _guard_employee_change(actor,target_access=serializer.instance,new_role=data.get("role"),requested_codes=requested)
        if "sport_unit_ids" in serializer.validated_data and self._employee_actor.role != "owner":
            raise PermissionDenied("تخصیص واحد ورزشی فقط توسط مالک انجام می‌شود.")
        if "user" in serializer.validated_data and (
            serializer.validated_data["user"].pk != serializer.instance.user_id
        ):
            raise ValidationError({"user": "تغییر کاربر یک دسترسی مجاز نیست."})
        access = serializer.save()
        if (actor.role=="owner" and "sport_unit_ids" in data and not access.gym.sport_units_enabled
            and hasattr(access,"onboarding_unit_scope") and access.role!="owner"
            and any(getattr(unit,"owner_setup_pending",False) for unit in access.sport_units.all())):
            access.onboarding_unit_scope=True
            access.save(update_fields=["onboarding_unit_scope"])
        _audit(self.request.user, access.gym, "employee.update", access,
               {"permission_team_id":access.permission_team_id,"codes":list(access.permissions.values_list("code",flat=True))})

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        self._employee_gym, self._employee_actor = _employee_actor(request, self.kwargs["gym_id"])
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        _guard_employee_change(self._employee_actor, target_access=instance)
        # Revoke the grant without deleting the account/history or other gyms.
        instance.is_active = False
        instance.save(update_fields=["is_active"])
        _audit(self.request.user, instance.gym, "employee.deactivate", instance)


@extend_schema(tags=["gym-mgmt-employees"])
class EmployeePermissionsView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    def _payload(self, access, actor):
        from .permissions import explicit_permission_codes, effective_permission_codes, inherits_role_defaults
        grantable = effective_permission_codes(actor)
        return {
            "codes": sorted(explicit_permission_codes(access)),
            "effective_permissions": sorted(effective_permission_codes(access)),
            "use_role_defaults": inherits_role_defaults(access),
            "permission_team_id":access.permission_team_id,
            "permission_team_name":access.permission_team.name if access.permission_team_id else None,
            "available_permissions": [{"code": c, "label": label} for c, label in StaffPermission.CODE_CHOICES if c in grantable],
        }

    def get(self, request, gym_id, pk):
        _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "employee.view")
        actor = get_staff_access(request.user, gym_id)
        access = get_object_or_404(GymStaffAccess, id=pk, gym_id=gym_id)
        return Response(self._payload(access, actor))

    @transaction.atomic
    def put(self, request, gym_id, pk):
        from .permission_teams import active_team, assignment_codes, set_assignment
        gym, actor = _employee_actor(request, gym_id)
        access = get_object_or_404(GymStaffAccess.objects.select_for_update(), id=pk, gym_id=gym_id)
        ser = StaffPermissionAssignSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        codes = ser.validated_data["codes"]
        defaults = ser.validated_data["use_role_defaults"]
        team_id=ser.validated_data.get("permission_team_id")
        if actor.role!="owner" and (team_id or access.permission_team_id):
            raise PermissionDenied("تغییر گروه مجوزها فقط توسط مالک انجام می‌شود.")
        team=active_team(gym_id,team_id) if team_id else None
        mode="team" if team else ("default" if defaults else "custom")
        _guard_employee_change(actor,target_access=access,requested_codes=assignment_codes(access.role,mode,codes,team))
        if access.role=="owner":
            raise PermissionDenied("مالک همواره تمام مجوزهای باشگاه را دارد.")
        set_assignment(access,mode,codes,team)
        _audit(request.user,gym,"employee.permissions",access,
               {"codes":list(access.permissions.values_list("code",flat=True)),"use_role_defaults":access.use_role_defaults,
                "permission_team_id":access.permission_team_id})
        return Response(self._payload(access, actor))


def _manual_attendance_queryset(gym_id):
    return GymVisit.objects.filter(gym_id=gym_id, token__isnull=True).exclude(
        Q(source="token") | Q(customer__source="token") | Q(customer__fitopia_user__isnull=False)
    )


@extend_schema(tags=["gym-mgmt-attendance"])
class CheckInView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    @transaction.atomic
    def post(self, request, gym_id):
        gym = _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "attendance.create")
        ser = CheckInSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        customer = get_object_or_404(
            GymCustomer.objects.select_for_update(), id=ser.validated_data["customer_id"],
            gym_id=gym_id, source="manual", fitopia_user__isnull=True,
        )
        sport_id = ser.validated_data.get("sport_id")
        if sport_id is not None and not gym.sports.filter(pk=sport_id).exists():
            raise ValidationError({"sport_id": "این رشته در باشگاه تعریف نشده است."})
        if GymVisit.objects.filter(customer=customer, is_open=True).exists():
            raise ValidationError("این مشتری هم‌اکنون داخل باشگاه است.")
        now = timezone.now()
        visit = GymVisit.objects.create(
            gym=gym,
            customer=customer,
            sport_id=ser.validated_data.get("sport_id"),
            price=0,
            source=ser.validated_data["method"],
            method=ser.validated_data["method"],
            check_in_at=now,
            is_open=True,
            registered_by=request.user,
            guest_name=customer.full_name,
            guest_phone=customer.phone or "",
        )
        customer.last_visit_at = now
        customer.sessions_used = (customer.sessions_used or 0) + 1
        if customer.sessions_remaining is not None and customer.sessions_remaining > 0:
            customer.sessions_remaining -= 1
        customer.save(update_fields=[
            "last_visit_at", "sessions_used", "sessions_remaining", "updated_at"
        ])
        _audit(request.user, gym, "attendance.check_in", visit)
        return Response(GymVisitSerializer(visit).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["gym-mgmt-attendance"])
class CheckOutView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    @transaction.atomic
    def post(self, request, gym_id):
        gym = _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "attendance.create")
        ser = CheckOutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        visit = get_object_or_404(
            _manual_attendance_queryset(gym_id).select_for_update(of=("self",)), id=ser.validated_data["visit_id"]
        )
        if not visit.is_open:
            raise ValidationError("این حضور قبلاً بسته شده یا ورود ثبت نشده است.")
        visit.check_out_at = timezone.now()
        visit.is_open = False
        visit.save(update_fields=["check_out_at", "is_open"])
        _audit(request.user, gym, "attendance.check_out", visit)
        return Response(GymVisitSerializer(visit).data)


@extend_schema(tags=["gym-mgmt-attendance"])
class AttendanceListView(generics.ListAPIView):
    pagination_class = OptionalPageNumberPagination
    serializer_class = GymVisitSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        _require_perm(self.request.user, gym_id, "attendance.view")
        qs = _manual_attendance_queryset(gym_id).select_related("customer", "sport")
        if self.request.query_params.get("open") == "1":
            qs = qs.filter(is_open=True)
        if self.request.query_params.get("today") == "1":
            today = timezone.localdate()
            qs = qs.filter(created_at__date=today)
        customer_id = self.request.query_params.get("customer_id")
        if customer_id:
            try:
                qs = qs.filter(customer_id=int(customer_id))
            except (TypeError, ValueError):
                raise ValidationError({"customer_id": "باید عدد صحیح باشد."})
        return qs


@extend_schema(tags=["gym-mgmt-attendance"])
class AttendanceStatsView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    def get(self, request, gym_id):
        _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "attendance.view")
        today = timezone.localdate()
        month_start = today.replace(day=1)
        base = _manual_attendance_queryset(gym_id)
        return Response({
            "today_visits": base.filter(created_at__date=today).count(),
            "currently_inside": base.filter(is_open=True).count(),
            "month_visits": base.filter(created_at__date__gte=month_start).count(),
            "total_visits": base.count(),
        })


@extend_schema(tags=["gym-mgmt-finance"])
class FinanceTransactionListCreateView(generics.ListCreateAPIView):
    pagination_class = OptionalPageNumberPagination
    serializer_class = FinanceTransactionSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        _require_perm(self.request.user, gym_id, "finance.view")
        qs = FinanceTransaction.objects.filter(gym_id=gym_id).annotate(
            completed_refunds=Sum("refunds__amount", filter=Q(refunds__status="completed"), default=0),
        )
        t = self.request.query_params.get("type")
        if t in ("income", "expense"):
            qs = qs.filter(type=t)
        return qs

    def perform_create(self, serializer):
        gym = _gym_or_403(self.request.user, self.kwargs["gym_id"])
        _require_perm(self.request.user, gym.id, "finance.create")
        with transaction.atomic():
            Gym.objects.select_for_update().get(pk=gym.pk)
            data = serializer.validated_data
            reference = data.get("reference_number", "")
            if reference and FinanceTransaction.objects.filter(
                gym=gym, type=data["type"], reference_number=reference,
                payment_method=data.get("payment_method", "cash"),
            ).exists():
                raise ValidationError({"reference_number": "کد پیگیری قبلاً ثبت شده است."})
            tx = serializer.save(gym=gym, created_by=self.request.user)
            _audit(self.request.user, gym, "finance.create", tx)


@extend_schema(tags=["gym-mgmt-finance"])
class CustomerPaymentListCreateView(generics.ListCreateAPIView):
    pagination_class = OptionalPageNumberPagination
    serializer_class = CustomerPaymentSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        _require_perm(self.request.user, gym_id, "finance.view")
        return payment_queryset(CustomerPayment.objects.filter(
            gym_id=gym_id, customer__source="manual", customer__fitopia_user__isnull=True,
        ))

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        gym = _gym_or_403(request.user, self.kwargs["gym_id"])
        _require_perm(request.user, gym.id, "finance.create")
        Gym.objects.select_for_update().get(pk=gym.pk)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = data.get("idempotency_key")
        if key:
            previous = CustomerPayment.objects.filter(gym=gym, idempotency_key=key).select_related("related_transaction").first()
            if previous:
                initial = previous.related_transaction.amount if previous.related_transaction_id else 0
                expected = (data["customer"].pk, data["total_price"], data.get("amount_paid", 0), data.get("discount", 0),
                            data.get("description", ""), data.get("payment_method", "cash"), data.get("reference_number", ""),
                            getattr(data.get("related_course"), "pk", None))
                actual = (previous.customer_id, previous.total_price, initial, previous.discount,
                          previous.description, previous.payment_method, previous.reference_number, previous.related_course_id)
                if actual != expected:
                    raise ValidationError("شناسه تکرار درخواست با پرداخت دیگری ثبت شده است.")
                return Response(self.get_serializer(previous).data)
        customer = data["customer"]
        # Recheck source while holding the same customer row lock as deletion.
        customer = get_object_or_404(GymCustomer.objects.select_for_update(), pk=customer.pk,
                                      gym=gym, source="manual", fitopia_user__isnull=True)
        self.perform_create(serializer)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        gym = _gym_or_403(self.request.user, self.kwargs["gym_id"])
        _require_perm(self.request.user, gym.id, "finance.create")
        customer = serializer.validated_data["customer"]
        if customer.gym_id != gym.id:
            raise ValidationError("مشتری متعلق به این باشگاه نیست.")
        with transaction.atomic():
            data = serializer.validated_data
            reference = data.get("reference_number", "")
            if data.get("amount_paid", 0) > 0 and reference and FinanceTransaction.objects.filter(
                gym=gym, type="income", reference_number=reference,
                payment_method=data.get("payment_method", "cash"),
            ).exists():
                raise ValidationError({"reference_number": "کد پیگیری قبلاً ثبت شده است."})
            payment = serializer.save(gym=gym, created_by=self.request.user)
            if payment.amount_paid > 0:
                tx = FinanceTransaction.objects.create(
                    gym=gym,
                    type="income",
                    category="course" if payment.related_course_id else "membership",
                    amount=payment.amount_paid,
                    date=timezone.localdate(),
                    description=payment.description or f"پرداخت مشتری {customer.full_name}",
                    payment_method=payment.payment_method,
                    reference_number=payment.reference_number,
                    customer=customer,
                    course=payment.related_course,
                    created_by=self.request.user,
                    status="completed",
                )
                payment.related_transaction = tx
                payment.save(update_fields=["related_transaction"])
            _audit(self.request.user, gym, "payment.create", payment)


@extend_schema(tags=["gym-mgmt-finance"])
class CustomerInstallmentView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    @staticmethod
    def get_payment(gym_id, pk):
        return get_object_or_404(payment_queryset(CustomerPayment.objects.filter(
            gym_id=gym_id, customer__source="manual", customer__fitopia_user__isnull=True,
        )), pk=pk)

    @extend_schema(responses=CustomerPaymentSerializer, summary="مانده بدهی و اقساط پرداخت مشتری")
    def get(self, request, gym_id, pk):
        _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "finance.view")
        return Response(CustomerPaymentSerializer(self.get_payment(gym_id, pk)).data)

    @extend_schema(request=CustomerInstallmentSerializer,
                   responses={201: CustomerPaymentSerializer, 200: CustomerPaymentSerializer},
                   summary="ثبت دریافتی واقعی قسط با شناسه یکتای درخواست")
    @transaction.atomic
    def post(self, request, gym_id, pk):
        gym = _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "finance.create")
        # Serialize collection and refund mutations on the gym ledger.
        Gym.objects.select_for_update().get(pk=gym.pk)
        serializer = CustomerInstallmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payment = get_object_or_404(CustomerPayment.objects.select_for_update(of=("self",)).filter(
            gym_id=gym_id, customer__source="manual", customer__fitopia_user__isnull=True,
        ), pk=pk)
        previous = payment.installments.filter(idempotency_key=data["idempotency_key"]).select_related("transaction").first()
        if previous:
            actual = (previous.transaction.amount, previous.transaction.payment_method,
                      previous.transaction.reference_number)
            expected = (data["amount"], data["payment_method"], data["reference_number"])
            if actual != expected:
                raise ValidationError("شناسه تکرار درخواست با پرداخت دیگری ثبت شده است.")
            return Response(CustomerPaymentSerializer(self.get_payment(gym_id, pk)).data)
        # Prefer the stored historical initial and installment receipts. Older
        # records can have no initial linked transaction, but gross amount is
        # still an explicitly recorded obligation/payment.
        if data["amount"] > payment.remaining_balance:
            raise ValidationError({"amount": "پرداخت نمی‌تواند از مانده بدهی بیشتر باشد."})
        if payment.amount_paid + data["amount"] > 2147483647:
            raise ValidationError({"amount": "مبلغ از محدوده حسابداری خارج است."})
        if data["reference_number"] and FinanceTransaction.objects.filter(
            gym=gym, type="income", reference_number=data["reference_number"],
            payment_method=data["payment_method"],
        ).exists():
            raise ValidationError({"reference_number": "کد پیگیری قبلاً ثبت شده است."})
        tx = FinanceTransaction.objects.create(
            gym=gym, type="income", category="course" if payment.related_course_id else "membership",
            amount=data["amount"], date=timezone.localdate(), description="دریافت قسط پرداخت مشتری",
            payment_method=data["payment_method"], reference_number=data["reference_number"],
            customer_id=payment.customer_id, course_id=payment.related_course_id, created_by=request.user,
            status="completed",
        )
        installment = CustomerPaymentInstallment.objects.create(
            payment=payment, transaction=tx, idempotency_key=data["idempotency_key"],
        )
        payment.amount_paid += data["amount"]
        payment.save(update_fields=["amount_paid"])
        _audit(request.user, gym, "payment.installment", installment)
        return Response(CustomerPaymentSerializer(self.get_payment(gym_id, pk)).data, status=201)


@extend_schema(tags=["gym-mgmt-finance"])
class RefundCreateView(generics.ListCreateAPIView):
    serializer_class = RefundSerializer
    permission_classes = [IsUnscopedGymStaff]
    pagination_class = OptionalPageNumberPagination

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        _require_perm(self.request.user, gym_id, "finance.view")
        return Refund.objects.filter(gym_id=gym_id, original_transaction__gym_id=gym_id)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        gym = _gym_or_403(request.user, self.kwargs["gym_id"])
        _require_perm(request.user, gym.id, "finance.refund")
        Gym.objects.select_for_update().get(pk=gym.pk)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = data.get("idempotency_key")
        if key:
            previous = Refund.objects.filter(gym=gym, idempotency_key=key).first()
            if previous:
                if (previous.original_transaction_id != data["original_transaction"].pk or
                    previous.amount != data["amount"] or previous.reason != data.get("reason", "")):
                    raise ValidationError("شناسه تکرار درخواست با استرداد دیگری ثبت شده است.")
                return Response(self.get_serializer(previous).data)
        self.perform_create(serializer)
        return Response(serializer.data, status=201)

    def perform_create(self, serializer):
        gym = _gym_or_403(self.request.user, self.kwargs["gym_id"])
        _require_perm(self.request.user, gym.id, "finance.refund")
        with transaction.atomic():
            tx = FinanceTransaction.objects.select_for_update().get(
                pk=serializer.validated_data["original_transaction"].pk
            )
            if tx.gym_id != gym.id:
                raise ValidationError("تراکنش متعلق به این باشگاه نیست.")
            if tx.type != "income" or tx.status != "completed":
                raise ValidationError("فقط درآمد دریافت‌شده و هنوز مسترد نشده قابل استرداد است.")
            already = Refund.objects.filter(
                original_transaction=tx, status="completed"
            ).aggregate(s=Sum("amount"))["s"] or 0
            if already + serializer.validated_data["amount"] > tx.amount:
                raise ValidationError(
                    "مجموع استردادها نمی‌تواند از مبلغ تراکنش بیشتر شود."
                )
            refund = serializer.save(
                gym=gym, operator=self.request.user, status="completed",
                completed_at=timezone.now(),
            )
            if already + refund.amount >= tx.amount:
                tx.status = "refunded"
                tx.save(update_fields=["status"])
            _audit(self.request.user, gym, "refund.create", refund)


@extend_schema(tags=["gym-mgmt-finance"])
class FinanceReportView(views.APIView):
    permission_classes = [IsUnscopedGymStaff]

    def get(self, request, gym_id):
        _gym_or_403(request.user, gym_id)
        _require_perm(request.user, gym_id, "finance.report")
        today = timezone.localdate()
        month_start = today.replace(day=1)
        # Refunded income was genuinely received on its original date, and
        # refund cash leaves on the refund date, including partial refunds.
        base = FinanceTransaction.objects.filter(
            gym_id=gym_id, status__in=("completed", "refunded"),
        )
        from django.db.models.functions import Coalesce
        refunds = Refund.objects.filter(gym_id=gym_id, status="completed",
                                        original_transaction__gym_id=gym_id).annotate(
            effective_at=Coalesce("completed_at", "created_at")
        )

        def agg(qs, refund_qs):
            income = qs.filter(type="income").aggregate(s=Sum("amount", default=0))["s"]
            expense = qs.filter(type="expense").aggregate(s=Sum("amount", default=0))["s"]
            refunded = refund_qs.aggregate(s=Sum("amount", default=0))["s"]
            return {"income": income, "expense": expense + refunded,
                    "refunds": refunded, "net": income - expense - refunded}

        by_category = list(
            base.filter(type="income").values("category").annotate(
                total=Sum("amount")
            ).order_by("-total")
        )
        debts = []
        for p in payment_queryset(CustomerPayment.objects.filter(
            gym_id=gym_id, customer__source="manual", customer__fitopia_user__isnull=True,
        )):
            bal = p.remaining_balance
            if bal > 0:
                debts.append({
                    "customer_id": p.customer_id,
                    "customer_name": p.customer.full_name,
                    "remaining": bal,
                    "payment_id": p.id,
                })

        return Response({
            "daily": agg(base.filter(date=today), refunds.filter(effective_at__date=today)),
            "monthly": agg(base.filter(date__gte=month_start, date__lte=today),
                           refunds.filter(effective_at__date__gte=month_start, effective_at__date__lte=today)),
            "income_by_category": by_category,
            "outstanding_balances": debts,
        })


@extend_schema(tags=["gym-mgmt-audit"])
class AuditLogListView(generics.ListAPIView):
    serializer_class = AuditLogSerializer
    permission_classes = [IsUnscopedGymStaff]

    def get_queryset(self):
        gym_id = self.kwargs["gym_id"]
        _gym_or_403(self.request.user, gym_id)
        access = get_staff_access(self.request.user, gym_id)
        if not access or not (user_has_perm(self.request.user, gym_id, "employee.view")
                              and user_has_perm(self.request.user, gym_id, "finance.report")):
            raise PermissionDenied("مجوز مشاهده لاگ باشگاه را ندارید.")
        return AuditLog.objects.filter(gym_id=gym_id)[:200]
