"""Coach business APIs: public profile, plans/billing, self-onboarding, chat, student history and the public
coach directory (for the member app)."""
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status, views
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.private_media import PrivateImageField
from gym_panel.coach_models import CoachStudent
from gym_panel.permissions import IsGymStaff

from . import business as biz
from .models import (BodyMeasurement, CoachAppointment, CoachConversation, CoachFee, CoachMessage, CoachPayment, CoachPlan,
                     CoachPlanPayment, CoachProfile, PersonalRecord, ProgressPhoto, WorkoutSession, WorkoutTemplate)
from .permissions import IsCoachOnly, ensure_coach


# ── serializers ─────────────────────────────────────────────────
class CoachProfileSerializer(serializers.ModelSerializer):
    avatar = PrivateImageField(required=False, allow_null=True)

    class Meta:
        model = CoachProfile
        fields = ["handle", "display_name", "avatar", "headline", "bio", "experience_years", "specialties", "certifications",
                  "achievements", "city", "instagram", "accepts_online", "is_public", "is_verified", "is_featured"]
        read_only_fields = ["is_verified", "is_featured"]

    def validate_handle(self, v):
        h = biz.normalize_handle(v)
        if not biz.handle_available(h, getattr(self.instance, "user", None)):
            raise serializers.ValidationError("این نام کاربری قبلاً گرفته شده است.")
        return h

    def validate_specialties(self, v):
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise serializers.ValidationError("فهرست تخصص‌ها نامعتبر است.")
        return [x.strip()[:40] for x in v if x.strip()][:12]

    def validate_certifications(self, v):
        if not isinstance(v, list):
            raise serializers.ValidationError("فهرست مدارک نامعتبر است.")
        out = []
        for c in v[:20]:
            if isinstance(c, dict) and str(c.get("title", "")).strip():
                out.append({"title": str(c["title"])[:120], "issuer": str(c.get("issuer", ""))[:120], "year": str(c.get("year", ""))[:4]})
        return out

    def validate_experience_years(self, v):
        if v is not None and v > 60:
            raise serializers.ValidationError("سابقه نامعتبر است.")
        return v


class CoachPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachPlan
        fields = ["id", "name", "code", "description", "price", "duration_days", "student_limit", "features", "is_free"]


class PlanPaymentSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source="plan.name", read_only=True)

    class Meta:
        model = CoachPlanPayment
        fields = ["id", "plan", "plan_name", "amount", "status", "is_test", "created_at", "verified_at"]


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachMessage
        fields = ["id", "sender_role", "text", "read_at", "created_at"]


def _txt(v):
    v = (v or "").strip()
    if not v:
        raise ValidationError({"text": "متن پیام را وارد کنید."})
    if len(v) > 2000:
        raise ValidationError({"text": "پیام حداکثر ۲۰۰۰ نویسه است."})
    return v


# ── coach: public profile ───────────────────────────────────────
class MyPublicProfileView(views.APIView):
    """GET/PATCH the coach's public profile (created on first GET)."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _prof(self, request):
        coach = ensure_coach(request.user)
        return biz.ensure_public_profile(request.user, display_name=coach.full_name)

    def get(self, request):
        return Response(CoachProfileSerializer(self._prof(request), context={"request": request}).data)

    def patch(self, request):
        s = CoachProfileSerializer(self._prof(request), data=request.data, partial=True, context={"request": request})
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)


class HandleCheckView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            h = biz.normalize_handle(request.query_params.get("handle"))
        except ValidationError as e:
            return Response({"available": False, "detail": e.detail.get("handle")})
        return Response({"handle": h, "available": biz.handle_available(h, request.user)})


# ── coach: plans & billing ──────────────────────────────────────
class BillingView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request):
        ensure_coach(request.user)
        plan, sub = biz.current_plan(request.user)
        used = biz.active_student_count(request.user)
        return Response({
            "plan": CoachPlanSerializer(plan).data if plan else None,
            "ends_at": sub.ends_at if sub else None,
            "students_used": used, "student_limit": plan.student_limit if plan else 2,
            "plans": CoachPlanSerializer(CoachPlan.objects.filter(is_active=True).filter(Q(is_free=True) | Q(price__gt=0)), many=True).data,
            "payments": PlanPaymentSerializer(CoachPlanPayment.objects.filter(user=request.user).select_related("plan")[:20], many=True).data,
        })


class PlanPurchaseView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    def post(self, request):
        from subscriptions.payments import GatewayError, PaymentUnavailable, get_provider, new_expiry
        ensure_coach(request.user)
        plan = get_object_or_404(CoachPlan, pk=request.data.get("plan_id"), is_active=True)
        if plan.is_free or plan.price == 0:
            return Response({"detail": "این پلن نیاز به خرید ندارد.", "code": "free_plan"}, status=400)
        try:
            provider = get_provider()
        except PaymentUnavailable:
            return Response({"detail": "پرداخت آنلاین در حال حاضر فعال نیست.", "code": "payment_unavailable"}, status=503)
        with transaction.atomic():
            CoachPlanPayment.objects.filter(user=request.user, status="pending", expires_at__lte=timezone.now()).update(status="expired")
            txn = CoachPlanPayment.objects.create(user=request.user, plan=plan, amount=plan.price, provider=provider.name,
                                                  is_test=provider.name == "test", expires_at=new_expiry())
            callback = request.build_absolute_uri(f"/api/coach-panel/billing/callback/{provider.name}/")
            try:
                init = provider.initiate(txn, callback)
            except GatewayError as exc:
                transaction.set_rollback(True)
                return Response({"detail": getattr(exc, "user_message", "") or "ارتباط با درگاه پرداخت برقرار نشد؛ بعداً تلاش کنید.", "code": "gateway_error"}, status=502)
            txn.authority = init.authority
            txn.save(update_fields=["authority"])
        redirect = f"/app/billing?test_payment={txn.pk}" if txn.is_test else init.redirect_url
        return Response({"payment_id": txn.pk, "amount": txn.amount, "redirect_url": redirect, "is_test": txn.is_test}, status=202)


class PlanPaymentStatusView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        txn = get_object_or_404(CoachPlanPayment.objects.select_related("plan"), pk=pk, user=request.user)
        if txn.status == "pending" and not txn.is_test:
            try:
                txn = biz.verify_plan_payment(pk)
            except Exception:  # noqa: BLE001 gateway hiccup → stay pending
                pass
        return Response(PlanPaymentSerializer(txn).data)


class PlanTestCompleteView(views.APIView):
    """Only with PAYMENT_MODE=test: owner records approve/fail/cancel; activation still goes through verify."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from subscriptions.payments import payment_mode
        if payment_mode() != "test":
            return Response({"detail": "یافت نشد."}, status=404)
        action = request.data.get("action")
        if action not in ("approve", "fail", "cancel"):
            return Response({"detail": "action نامعتبر است."}, status=400)
        txn = get_object_or_404(CoachPlanPayment, pk=pk, user=request.user, is_test=True)
        if txn.status == "pending":
            if action == "cancel":
                txn.status = "cancelled"
                txn.save(update_fields=["status"])
            else:
                txn.test_decision = "approved" if action == "approve" else "failed"
                txn.save(update_fields=["test_decision"])
                txn = biz.verify_plan_payment(pk)
        return Response(PlanPaymentSerializer(txn).data)


class PlanPaymentCallbackView(views.APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    def get(self, request, provider_name):
        return self._handle(request, provider_name)

    def post(self, request, provider_name):
        return self._handle(request, provider_name)

    def _handle(self, request, provider_name):
        from subscriptions.payments import GatewayError, PaymentUnavailable, get_provider
        try:
            provider = get_provider()
        except PaymentUnavailable:
            return Response({"detail": "درگاه پرداخت فعال نیست."}, status=503)
        if provider.name != provider_name:
            return Response({"detail": "درگاه نامعتبر است."}, status=404)
        authority = provider.extract_authority(request)
        txn = CoachPlanPayment.objects.filter(authority=authority, provider=provider.name).first() if authority else None
        if not txn:
            return Response({"detail": "تراکنش یافت نشد."}, status=404)
        try:
            txn = biz.verify_plan_payment(txn.pk)
        except GatewayError:
            pass
        target = getattr(settings, "COACH_PAYMENT_RESULT_URL", "")
        if target and request.method == "GET":
            sep = "&" if "?" in target else "?"
            return HttpResponseRedirect(f"{target}{sep}payment={txn.pk}&status={txn.status}")
        return Response({"payment_id": txn.pk, "status": txn.status}, status=200 if txn.status == "paid" else 202)


# ── self-onboarding ─────────────────────────────────────────────
class OnboardView(views.APIView):
    """A signed-in Fitopia user becomes an independent coach (free plan, own workspace, public handle)."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_register"

    def post(self, request):
        name = (request.data.get("full_name") or request.user.full_name or "").strip()
        if len(name) < 3:
            raise ValidationError({"full_name": "نام و نام خانوادگی را کامل وارد کنید."})
        coach, created = biz.onboard_independent_coach(
            request.user, name[:100], (request.data.get("specialty") or "").strip()[:100],
            (request.data.get("city") or "").strip()[:60], request.data.get("handle") or None,
        )
        return Response({"gym_id": coach.gym_id, "coach_id": coach.id, "created": created,
                         "handle": request.user.coach_public_profile.handle}, status=201 if created else 200)


# ── chat (coach side) ───────────────────────────────────────────
class CoachChatListView(views.APIView):
    """Every active student, with conversation info (unread from student, last message)."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        coach = ensure_coach(request.user, gym_id)
        convs = {c.student_id: c for c in CoachConversation.objects.filter(coach=coach).annotate(
            unread=Count("messages", filter=Q(messages__sender_role="student", messages__read_at__isnull=True)))}
        rows = []
        for st in CoachStudent.objects.filter(coach=coach, is_active=True).order_by("full_name"):
            c = convs.get(st.id)
            lm = c.messages.order_by("-created_at").first() if c else None
            rows.append({"student": st.id, "student_name": st.full_name, "has_app": bool(st.fitopia_user_id),
                         "conversation": c.id if c else None, "unread": getattr(c, "unread", 0) if c else 0,
                         "last_text": lm.text[:120] if lm else "", "last_at": lm.created_at if lm else None,
                         "last_from": lm.sender_role if lm else None})
        rows.sort(key=lambda r: (r["last_at"] is None, -(r["last_at"].timestamp() if r["last_at"] else 0), r["student_name"]))
        return Response(rows)


class CoachChatMessagesView(views.APIView):
    """GET ?after=<id> (polling) marks student messages read; POST {text} sends."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def _conv(self, request, gym_id, student_id, create=False):
        coach = ensure_coach(request.user, gym_id)
        st = get_object_or_404(CoachStudent, pk=student_id, coach=coach)
        conv = CoachConversation.objects.filter(student=st).first()
        if conv is None and create:
            conv = CoachConversation.objects.create(coach=coach, student=st)
        return conv

    def get(self, request, gym_id, student_id):
        conv = self._conv(request, gym_id, student_id)
        if not conv:
            return Response([])
        qs = conv.messages.all()
        after = request.query_params.get("after")
        if after and after.isdigit():
            qs = qs.filter(id__gt=int(after))
        conv.messages.filter(sender_role="student", read_at__isnull=True).update(read_at=timezone.now())
        return Response(MessageSerializer(qs.order_by("created_at")[:300], many=True).data)

    def post(self, request, gym_id, student_id):
        text = _txt(request.data.get("text"))
        conv = self._conv(request, gym_id, student_id, create=True)
        m = CoachMessage.objects.create(conversation=conv, sender=request.user, sender_role="coach", text=text)
        conv.last_message_at = m.created_at
        conv.save(update_fields=["last_message_at"])
        return Response(MessageSerializer(m).data, status=201)


# ── chat (student side, for the member app) ─────────────────────
class StudentChatListView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        out = []
        for st in CoachStudent.objects.filter(fitopia_user=request.user, is_active=True).select_related("coach", "gym"):
            c = CoachConversation.objects.filter(student=st).first()
            out.append({"student_link": st.id, "coach_name": st.coach.full_name, "gym_name": st.gym.name if st.gym.kind == "gym" else "",
                        "unread": c.messages.filter(sender_role="coach", read_at__isnull=True).count() if c else 0})
        return Response(out)


class StudentChatMessagesView(views.APIView):
    permission_classes = [IsAuthenticated]

    def _conv(self, request, link_id, create=False):
        st = get_object_or_404(CoachStudent, pk=link_id, fitopia_user=request.user, is_active=True)
        conv = CoachConversation.objects.filter(student=st).first()
        if conv is None and create:
            conv = CoachConversation.objects.create(coach=st.coach, student=st)
        return conv

    def get(self, request, link_id):
        conv = self._conv(request, link_id)
        if not conv:
            return Response([])
        conv.messages.filter(sender_role="coach", read_at__isnull=True).update(read_at=timezone.now())
        return Response(MessageSerializer(conv.messages.order_by("created_at")[:300], many=True).data)

    def post(self, request, link_id):
        text = _txt(request.data.get("text"))
        conv = self._conv(request, link_id, create=True)
        m = CoachMessage.objects.create(conversation=conv, sender=request.user, sender_role="student", text=text)
        conv.last_message_at = m.created_at
        conv.save(update_fields=["last_message_at"])
        return Response(MessageSerializer(m).data, status=201)


# ── student history (timeline) ──────────────────────────────────
class StudentHistoryView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id, pk):
        from gym_panel.coach_models import DietProgram, SupplementProgram, TrainingProgram
        coach = ensure_coach(request.user, gym_id)
        st = get_object_or_404(CoachStudent, pk=pk, coach=coach)
        ev = []

        def add(kind, at, title, detail="", ref=None):
            if at is not None:
                ev.append({"kind": kind, "at": at.isoformat() if hasattr(at, "isoformat") else str(at), "title": title, "detail": detail, "ref": ref})

        add("joined", st.created_at, "ثبت در فهرست شاگردان", st.notes[:120] if st.notes else "")
        for w in WorkoutSession.objects.filter(coach=coach, student=st).prefetch_related("sets")[:200]:
            add("workout", w.performed_at, w.title or "جلسهٔ تمرین", f"{w.sets.count()} ست" + (f"، {w.duration_minutes} دقیقه" if w.duration_minutes else ""), w.id)
        for p in PersonalRecord.objects.filter(coach=coach, student=st).select_related("exercise")[:200]:
            add("record", p.achieved_at, f"رکورد {p.exercise.name_fa or p.exercise.name}", f"{p.value} {p.unit}", p.id)
        for m in BodyMeasurement.objects.filter(coach=coach, student=st)[:200]:
            add("measurement", m.measured_at, "اندازه‌گیری بدن", f"وزن {m.weight_kg}" if m.weight_kg else "", m.id)
        for ph in ProgressPhoto.objects.filter(coach=coach, student=st)[:100]:
            add("photo", ph.taken_at, "عکس پیشرفت", ph.get_side_display(), ph.id)
        for model, label in ((TrainingProgram, "برنامهٔ تمرینی"), (DietProgram, "برنامهٔ غذایی"), (SupplementProgram, "برنامهٔ مکمل")):
            for p in model.objects.filter(coach=coach, student=st)[:100]:
                add("program", p.created_at, f"{label}: {p.title}", p.get_status_display(), p.id)
        for f in CoachFee.objects.filter(coach=coach, student=st)[:200]:
            add("fee", f.created_at, f"مبلغ: {f.title}", f"{f.amount:,} تومان", f.id)
        for p in CoachPayment.objects.filter(coach=coach, student=st)[:200]:
            add("payment", p.paid_at, "پرداخت شاگرد", f"{p.amount:,} تومان، {p.get_method_display()}", p.id)
        for a in CoachAppointment.objects.filter(coach=coach, student=st, starts_at__lte=timezone.now())[:200]:
            add("appointment", a.starts_at, a.title or "جلسهٔ برنامه‌ریزی‌شده", "انجام شد" if a.done else "انجام نشد", a.id)
        ev.sort(key=lambda e: e["at"], reverse=True)
        return Response({"student": {"id": st.id, "full_name": st.full_name}, "events": ev[:500]})


# ── public coach directory (member app) ─────────────────────────
def _public_card(p, request):
    coaches = p.user.coach_profiles.filter(is_active=True).select_related("gym")
    from .coaching_views import _img
    avatar = _img(p.avatar, request) if p.avatar else None
    return {"handle": p.handle, "display_name": p.display_name, "avatar": avatar, "headline": p.headline,
            "city": p.city, "experience_years": p.experience_years, "specialties": p.specialties,
            "is_verified": p.is_verified, "is_featured": p.is_featured, "accepts_online": p.accepts_online,
            "gyms": [{"id": c.gym_id, "name": c.gym.name} for c in coaches if c.gym.kind == "gym"]}


class PublicCoachListView(views.APIView):
    """?q= (name/handle/specialty/city) — verified and featured first."""
    permission_classes = [AllowAny]

    def get(self, request):
        qs = biz.coaches_public_qs()
        q = (request.query_params.get("q") or "").strip().lstrip("@")
        if q:
            qs = qs.filter(Q(display_name__icontains=q) | Q(handle__icontains=q.lower()) | Q(headline__icontains=q)
                           | Q(specialties__icontains=q) | Q(city__icontains=q))
        if request.query_params.get("city"):
            qs = qs.filter(city__icontains=request.query_params["city"])
        qs = qs.order_by("-is_featured", "-is_verified", "featured_rank", "display_name")[:50]
        return Response([_public_card(p, request) for p in qs])


class FeaturedCoachesView(views.APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response([_public_card(p, request) for p in biz.featured_coaches_qs()[:20]])


class PublicCoachDetailView(views.APIView):
    permission_classes = [AllowAny]

    def get(self, request, handle):
        p = get_object_or_404(biz.coaches_public_qs(), handle=handle.lower())
        data = _public_card(p, request)
        data.update({"bio": p.bio, "certifications": p.certifications, "achievements": p.achievements, "instagram": p.instagram})
        tpls = WorkoutTemplate.objects.filter(coach__user=p.user, is_public=True).prefetch_related("exercises")
        data["public_programs"] = [{"id": t.id, "title": t.title, "description": t.description, "level": t.level, "goal": t.goal,
                                    "duration_weeks": t.duration_weeks, "days_per_week": len({e.day_of_week for e in t.exercises.all()}),
                                    "exercises_count": len(t.exercises.all())} for t in tpls]
        return Response(data)
