"""Coaching marketplace flow between the Fitopia app (members) and the coach panel:

member: find coach → request a programme → coach accepts with a price (creates the student link + a fee)
→ member pays card-to-card to the coach's card and uploads the receipt → coach approves (creates a payment)
→ member sees programmes, exercise details, fees/payments history and chats with the coach.
"""
from django.db import transaction
from django.contrib.auth import get_user_model
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, views
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.private_media import PrivateImageField
from gym_panel.coach_models import CoachStudent, TrainingProgram
from gym_panel.permissions import IsGymStaff

from . import business as biz
from .banks import detect_bank, luhn_ok, mask, normalize_card
from .models import (CoachBankCard, CoachConversation, CoachFee, CoachingRequest, CoachMessage, CoachPayment, CoachProfile,
                     Exercise, PaymentReceipt)
from .permissions import IsCoachOnly, ensure_coach


def _fa(n):
    return f"{n:,}".translate(str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬"))


# ── helpers ─────────────────────────────────────────────────────
def card_json(c, full=True):
    bank = detect_bank(c.card_number)
    return {"id": c.id, "card_number": c.card_number if full else mask(c.card_number), "holder_name": c.holder_name,
            "bank_code": bank["code"], "bank_name": bank["name"], "sheba": c.sheba, "is_default": c.is_default}


def _img(f, request=None):
    """Absolute (signed when private) URL for an uploaded image."""
    if not f:
        return None
    from core.private_media import build_private_url, is_private_path
    if is_private_path(f.name):
        return build_private_url(f.name, request)
    return request.build_absolute_uri(f.url) if request is not None else f.url


def receipt_json(r, request=None):
    return {"id": r.id, "student": r.student_id, "student_name": r.student.full_name, "fee": r.fee_id,
            "fee_title": r.fee.title if r.fee_id else None, "amount": r.amount, "paid_at": r.paid_at, "ref_number": r.ref_number,
            "image": _img(r.image, request), "note": r.note, "status": r.status, "coach_note": r.coach_note,
            "card": card_json(r.card, full=False) if r.card_id else None, "created_at": r.created_at, "reviewed_at": r.reviewed_at}


def request_json(r, for_coach=True, request=None):
    prof = getattr(r.coach_user, "coach_public_profile", None)
    d = {"id": r.id, "kind": r.kind, "kind_label": r.get_kind_display(), "goal": r.goal, "message": r.message,
         "status": r.status, "status_label": r.get_status_display(), "price": r.price, "coach_note": r.coach_note,
         "student": r.student_id, "created_at": r.created_at, "responded_at": r.responded_at}
    if for_coach:
        d.update({"user_name": r.user.full_name or "کاربر فیتوپیا", "user_phone": r.user.phone_number if r.status == "accepted" else "",
                  "user_gender": r.user.gender})
    else:
        d.update({"coach_name": prof.display_name if prof else "", "coach_handle": prof.handle if prof else "",
                  "coach_avatar": _img(prof.avatar, request) if prof and prof.avatar else None})
    return d


class CardSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachBankCard
        fields = ["id", "card_number", "holder_name", "sheba", "is_default"]

    def validate_card_number(self, v):
        d = normalize_card(v)
        if len(d) != 16 or not luhn_ok(d):
            raise serializers.ValidationError("شمارهٔ کارت ۱۶ رقمی معتبر نیست.")
        return d

    def validate_sheba(self, v):
        s = normalize_card(v.replace("IR", "").replace("ir", "")) if v else ""
        if s and len(s) != 24:
            raise serializers.ValidationError("شمارهٔ شبا باید ۲۴ رقم بعد از IR باشد.")
        return f"IR{s}" if s else ""

    def validate_holder_name(self, v):
        if len(v.strip()) < 3:
            raise serializers.ValidationError("نام دارندهٔ کارت را کامل وارد کنید.")
        return v.strip()


# ── coach panel: bank cards ─────────────────────────────────────
class CoachCardsView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request):
        ensure_coach(request.user)
        return Response([card_json(c) for c in CoachBankCard.objects.filter(user=request.user, is_active=True)])

    def post(self, request):
        ensure_coach(request.user)
        s = CardSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if CoachBankCard.objects.filter(user=request.user, card_number=s.validated_data["card_number"], is_active=True).exists():
            raise ValidationError({"card_number": "این کارت قبلاً ثبت شده است."})
        if CoachBankCard.objects.filter(user=request.user, is_active=True).count() >= 5:
            raise ValidationError({"card_number": "حداکثر ۵ کارت می‌توانید ثبت کنید."})
        CoachBankCard.objects.filter(user=request.user, card_number=s.validated_data["card_number"], is_active=False).delete()
        first = not CoachBankCard.objects.filter(user=request.user, is_active=True).exists()
        card = s.save(user=request.user, bank_code=detect_bank(s.validated_data["card_number"])["code"],
                      is_default=s.validated_data.get("is_default") or first)
        if card.is_default:
            CoachBankCard.objects.filter(user=request.user).exclude(pk=card.pk).update(is_default=False)
        return Response(card_json(card), status=201)


class CoachCardDetailView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def patch(self, request, pk):
        card = get_object_or_404(CoachBankCard, pk=pk, user=request.user, is_active=True)
        s = CardSerializer(card, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        card = s.save(bank_code=detect_bank(s.validated_data.get("card_number", card.card_number))["code"])
        if card.is_default:
            CoachBankCard.objects.filter(user=request.user).exclude(pk=card.pk).update(is_default=False)
        return Response(card_json(card))

    def delete(self, request, pk):
        card = get_object_or_404(CoachBankCard, pk=pk, user=request.user, is_active=True)
        card.is_active = False  # keep history on receipts
        card.is_default = False
        card.save(update_fields=["is_active", "is_default"])
        nxt = CoachBankCard.objects.filter(user=request.user, is_active=True).first()
        if nxt and not CoachBankCard.objects.filter(user=request.user, is_active=True, is_default=True).exists():
            nxt.is_default = True
            nxt.save(update_fields=["is_default"])
        return Response(status=204)


# ── coach panel: incoming requests ──────────────────────────────
class CoachRequestsView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        ensure_coach(request.user, gym_id)
        qs = CoachingRequest.objects.filter(coach_user=request.user).select_related("user")
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)
        return Response([request_json(r, request=request) for r in qs[:200]])


class CoachRequestAcceptView(views.APIView):
    """POST {price, title?, note?} → student link (in this gym) + fee (when price > 0) + welcome chat message."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    @transaction.atomic
    def post(self, request, gym_id, pk):
        coach = ensure_coach(request.user, gym_id)
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        req = get_object_or_404(CoachingRequest.objects.select_for_update().select_related("user"), pk=pk, coach_user=request.user)
        if req.status != "pending":
            raise ValidationError({"detail": "این درخواست قبلاً بررسی شده است."})
        try:
            price = int(str(request.data.get("price", "0")).replace(",", "") or 0)
        except ValueError:
            raise ValidationError({"price": "مبلغ نامعتبر است."})
        if price < 0 or price > 1_000_000_000:
            raise ValidationError({"price": "مبلغ نامعتبر است."})
        u = req.user
        st = CoachStudent.objects.filter(coach=coach, fitopia_user=u).first()
        if st is None:
            biz.check_student_limit(request.user)
            st = CoachStudent.objects.create(coach=coach, gym=coach.gym, fitopia_user=u, full_name=u.full_name or "شاگرد",
                                             phone=u.phone_number or "", gender=u.gender or "", birth_date=getattr(u, "birth_date", None),
                                             goal=req.goal if req.goal in dict(CoachStudent.GOAL_CHOICES) else "")
        elif not st.is_active:
            biz.check_student_limit(request.user, exclude_pk=st.pk)
            st.is_active = True
            st.save(update_fields=["is_active"])
        fee = None
        if price:
            fee = CoachFee.objects.create(coach=coach, gym=coach.gym, student=st, amount=price,
                                          title=(request.data.get("title") or req.get_kind_display())[:120],
                                          due_date=timezone.localdate() + timezone.timedelta(days=3))
        req.status, req.price, req.student, req.fee = "accepted", price, st, fee
        req.coach_note = (request.data.get("note") or "")[:1000]
        req.responded_at = timezone.now()
        req.save()
        conv, _ = CoachConversation.objects.get_or_create(student=st, defaults={"coach": coach})
        text = f"درخواست «{req.get_kind_display()}» شما پذیرفته شد."
        if price:
            text += f" هزینه: {_fa(price)} تومان. لطفاً به کارت معرفی‌شده واریز و فیش را در اپ ارسال کنید."
        if req.coach_note:
            text += f"\n{req.coach_note}"
        m = CoachMessage.objects.create(conversation=conv, sender=request.user, sender_role="coach", text=text[:2000])
        conv.last_message_at = m.created_at
        conv.save(update_fields=["last_message_at"])
        return Response(request_json(req, request=request))


class CoachRequestRejectView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def post(self, request, gym_id, pk):
        ensure_coach(request.user, gym_id)
        req = get_object_or_404(CoachingRequest, pk=pk, coach_user=request.user)
        if req.status != "pending":
            raise ValidationError({"detail": "این درخواست قبلاً بررسی شده است."})
        req.status, req.coach_note, req.responded_at = "rejected", (request.data.get("note") or "")[:1000], timezone.now()
        req.save()
        return Response(request_json(req, request=request))


# ── coach panel: receipts ───────────────────────────────────────
class CoachReceiptsView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        coach = ensure_coach(request.user, gym_id)
        qs = PaymentReceipt.objects.filter(student__coach=coach).select_related("student", "fee", "card")
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("student_id", "").isdigit():
            qs = qs.filter(student_id=int(request.query_params["student_id"]))
        return Response([receipt_json(r, request) for r in qs[:200]])


class CoachReceiptReviewView(views.APIView):
    """POST /approve/ {amount?} creates a CoachPayment (method card); POST /reject/ {note}."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    @transaction.atomic
    def post(self, request, gym_id, pk, action):
        coach = ensure_coach(request.user, gym_id)
        # The fee is nullable. PostgreSQL rejects FOR UPDATE on the nullable
        # side of an outer join; lock the receipt/student and use the fee ID.
        r = get_object_or_404(PaymentReceipt.objects.select_for_update().select_related("student"), pk=pk, student__coach=coach)
        if r.status != "pending":
            raise ValidationError({"detail": "این فیش قبلاً بررسی شده است."})
        note = (request.data.get("note") or "")[:255]
        if action == "approve":
            amount = int(request.data.get("amount") or r.amount)
            if amount <= 0:
                raise ValidationError({"amount": "مبلغ نامعتبر است."})
            r.payment = CoachPayment.objects.create(coach=coach, gym=coach.gym, student=r.student, fee_id=r.fee_id, amount=amount,
                                                    paid_at=r.paid_at, method="card",
                                                    note=f"فیش کارت‌به‌کارت{f' — پیگیری {r.ref_number}' if r.ref_number else ''}"[:255])
            r.amount, r.status = amount, "approved"
        elif action == "reject":
            if not note:
                raise ValidationError({"note": "دلیل رد فیش را بنویسید تا شاگرد بداند."})
            r.status = "rejected"
        else:
            raise ValidationError({"detail": "عملیات نامعتبر است."})
        r.coach_note, r.reviewed_at = note, timezone.now()
        r.save()
        return Response(receipt_json(r, request))


# ── member app ──────────────────────────────────────────────────
class MyRequestsView(views.APIView):
    """GET my programme requests; POST {coach_handle, kind, goal, message}."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def get(self, request):
        qs = CoachingRequest.objects.filter(user=request.user).select_related("coach_user__coach_public_profile")
        return Response([request_json(r, for_coach=False, request=request) for r in qs[:100]])

    def post(self, request):
        prof = get_object_or_404(biz.coaches_public_qs(), handle=(request.data.get("coach_handle") or "").lower())
        if prof.user_id == request.user.id:
            raise ValidationError({"detail": "نمی‌توانید برای خودتان درخواست ثبت کنید."})
        kind = request.data.get("kind") or "training"
        if kind not in dict(CoachingRequest.KINDS):
            raise ValidationError({"kind": "نوع برنامه نامعتبر است."})
        if CoachingRequest.objects.filter(user=request.user, coach_user=prof.user, status="pending").exists():
            raise ValidationError({"detail": "درخواست قبلی شما برای این مربی هنوز در انتظار بررسی است."})
        r = CoachingRequest.objects.create(user=request.user, coach_user=prof.user, kind=kind, goal=(request.data.get("goal") or "")[:20],
                                           message=(request.data.get("message") or "").strip()[:1500])
        return Response(request_json(r, for_coach=False, request=request), status=201)


class MyRequestCancelView(views.APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        r = get_object_or_404(CoachingRequest, pk=pk, user=request.user)
        if r.status != "pending":
            raise ValidationError({"detail": "فقط درخواست در انتظار قابل لغو است."})
        r.status = "cancelled"
        r.save(update_fields=["status"])
        return Response(request_json(r, for_coach=False, request=request))


class MyCoachesView(views.APIView):
    """My coaches with bank cards, fees (paid/remaining), payments and receipts — the member's coaching finance."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        out = []
        for st in CoachStudent.objects.filter(fitopia_user=request.user, is_active=True).select_related("coach__user", "gym"):
            cu = st.coach.user
            prof = getattr(cu, "coach_public_profile", None) if cu else None
            fees = list(CoachFee.objects.filter(student=st).prefetch_related("payments"))
            pays = CoachPayment.objects.filter(student=st)
            due = sum(f.amount for f in fees)
            paid = pays.aggregate(s=Sum("amount"))["s"] or 0
            conv = CoachConversation.objects.filter(student=st).first()
            out.append({
                "link_id": st.id, "coach_name": prof.display_name if prof else st.coach.full_name, "coach_handle": prof.handle if prof else "",
                "coach_avatar": _img(prof.avatar, request) if prof and prof.avatar else None, "is_verified": bool(prof and prof.is_verified),
                "gym_name": st.gym.name if st.gym.kind == "gym" else "",
                "cards": [card_json(c) for c in CoachBankCard.objects.filter(user=cu, is_active=True)] if cu else [],
                "fees": [{"id": f.id, "title": f.title, "amount": f.amount, "due_date": f.due_date,
                          "paid": sum(p.amount for p in f.payments.all()), "created_at": f.created_at} for f in fees],
                "payments": [{"id": p.id, "amount": p.amount, "paid_at": p.paid_at, "method": p.get_method_display(),
                              "fee_title": p.fee.title if p.fee_id else None} for p in pays.select_related("fee")[:100]],
                "receipts": [receipt_json(r, request) for r in PaymentReceipt.objects.filter(student=st).select_related("student", "fee", "card")[:50]],
                "due": due, "paid": paid, "balance": due - paid,
                "unread": conv.messages.filter(sender_role="coach", read_at__isnull=True).count() if conv else 0,
            })
        return Response(out)


class MyReceiptsView(views.APIView):
    """POST multipart {link_id, amount, paid_at, image, fee?, card?, ref_number?, note?}."""
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        st = get_object_or_404(CoachStudent, pk=request.data.get("link_id"), fitopia_user=request.user, is_active=True)
        img = request.FILES.get("image")
        if not img:
            raise ValidationError({"image": "تصویر فیش را انتخاب کنید."})
        if img.size > 8 * 1024 * 1024 or not (img.content_type or "").startswith("image/"):
            raise ValidationError({"image": "فایل باید تصویر و کمتر از ۸ مگابایت باشد."})
        try:
            amount = int(normalize_card(str(request.data.get("amount", ""))) or 0)
        except ValueError:
            amount = 0
        if amount <= 0:
            raise ValidationError({"amount": "مبلغ واریزی را وارد کنید."})
        from django.utils.dateparse import parse_date
        paid_at = parse_date(str(request.data.get("paid_at") or "")) or timezone.localdate()
        if paid_at > timezone.localdate():
            raise ValidationError({"paid_at": "تاریخ واریز نمی‌تواند در آینده باشد."})
        fee = CoachFee.objects.filter(pk=request.data.get("fee"), student=st).first() if request.data.get("fee") else None
        card = CoachBankCard.objects.filter(pk=request.data.get("card"), user=st.coach.user).first() if request.data.get("card") else None
        if PaymentReceipt.objects.filter(student=st, status="pending").count() >= 5:
            raise ValidationError({"detail": "چند فیش در انتظار تأیید دارید؛ تا بررسی مربی صبر کنید."})
        r = PaymentReceipt.objects.create(student=st, fee=fee, card=card, amount=amount, paid_at=paid_at, image=img,
                                          ref_number=(request.data.get("ref_number") or "")[:40], note=(request.data.get("note") or "")[:255])
        conv, _ = CoachConversation.objects.get_or_create(student=st, defaults={"coach": st.coach})
        m = CoachMessage.objects.create(conversation=conv, sender=request.user, sender_role="student",
                                        text=f"فیش واریز {_fa(amount)} تومان ارسال شد و منتظر تأیید است.")
        conv.last_message_at = m.created_at
        conv.save(update_fields=["last_message_at"])
        return Response(receipt_json(r, request), status=201)


class MyExerciseView(views.APIView):
    """Exercise details for a member — only exercises used in programmes their coaches wrote for them."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        allowed = TrainingProgram.objects.filter(student__fitopia_user=request.user, student__is_active=True,
                                                 status__in=("active", "completed"), exercises__exercise_id=pk).exists()
        if not allowed:
            raise PermissionDenied("این حرکت در برنامه‌های شما نیست.")
        ex = get_object_or_404(Exercise, pk=pk)
        req = request
        images = [req.build_absolute_uri(u) if u.startswith("/") else u for u in ex.images or []]
        return Response({"id": ex.id, "name": ex.name, "name_fa": ex.name_fa, "name_en": ex.name_en, "images": images,
                         "steps": ex.steps, "instructions": ex.instructions, "primary_muscle": ex.get_primary_muscle_display() if ex.primary_muscle else "",
                         "target_muscles": ex.target_muscles, "secondary_muscles": ex.secondary_muscles, "equipment": ex.equipment,
                         "level": ex.get_level_display() if ex.level else "", "video_url": ex.video_url,
                         "sets_hint": ex.sets_hint, "reps_hint": ex.reps_hint, "rest_hint": ex.rest_hint,
                         "instructions_lang": "en" if ex.source == "free-exercise-db" else "fa"})
