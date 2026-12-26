import base64, json, re, hashlib, warnings
from datetime import timedelta
from io import BytesIO
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponse, Http404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from PIL import Image, ImageOps

def cipher(gym_id, salt="gym.bank"):
    return MultiFernet([Fernet(base64.urlsafe_b64encode(
        salted_hmac(salt,str(gym_id),secret=key,algorithm="sha256").digest()
    )) for key in [settings.SECRET_KEY,*settings.SECRET_KEY_FALLBACKS]])

def compact(value):
    return re.sub(r"[\s-]","",value).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789"))

def valid_card(value):
    value=compact(value)
    if not re.fullmatch(r"[0-9]{16}",value) or len(set(value))==1:
        raise ValidationError("شماره کارت بانکی معتبر ۱۶ رقمی وارد کنید.")
    if sum((int(x)*2-9 if int(x)*2>9 else int(x)*2) if i%2==0 else int(x) for i,x in enumerate(value))%10:
        raise ValidationError("رقم کنترل شماره کارت معتبر نیست.")
    return value

def valid_iban(value):
    value=compact(value).upper().removeprefix("IR")
    if not re.fullmatch("[0-9]{24}",value) or int(value[2:]+"1827"+value[:2])%97!=1 or len(set(value))==1:
        raise ValidationError("شماره شبای معتبر ایران وارد کنید.")
    return "IR"+value

def account_details(gym):
    from gym.models import GymBankAccount
    account=GymBankAccount.objects.filter(gym=gym).first()
    if not account:return {}
    details=json.loads(cipher(gym.pk).decrypt(bytes(account.encrypted_details)))
    if not isinstance(details,dict):raise ValueError("Invalid bank details")
    return details

def bank_ready(details):
    try:
        valid_card(details.get("card",""));valid_iban(details.get("iban",""));return True
    except (ValidationError,TypeError):
        return False

def scheduled_day(gym):
    from gym.models import GymPayoutSchedule
    value=GymPayoutSchedule.objects.filter(gym=gym).values_list("weekday",flat=True).first()
    return 2 if value is None else value

def payout_due(period_start,weekday):
    closed=period_start+timedelta(days=7)
    return closed+timedelta(days=(weekday-closed.weekday())%7)

def safe_receipt(upload):
    if upload is None or upload.size>5*1024*1024:
        raise ValidationError("تصویر رسید PNG/JPEG تا ۵ مگابایت الزامی است.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            img=Image.open(upload)
            if img.format not in ("PNG","JPEG") or img.width*img.height>8_000_000 or getattr(img,"n_frames",1)!=1:
                raise ValueError
            img.load()
            img=ImageOps.exif_transpose(img).convert("RGB")
            out=BytesIO();img.save(out,format="JPEG",quality=92,optimize=True)
            data=out.getvalue()
            if len(data)>5*1024*1024:raise ValueError
    except (OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise ValidationError("تصویر رسید معتبر نیست.")
    return data,hashlib.sha256(data).hexdigest()

def store_evidence(payout,receipt,digest):
    from gym.models import GymPayoutEvidence
    return GymPayoutEvidence.objects.create(payout=payout,encrypted_receipt=cipher(payout.gym_id,"gym.payout.receipt").encrypt(receipt),sha256=digest)

def receipt_response(payout):
    from gym.models import GymPayoutEvidence
    evidence=GymPayoutEvidence.objects.filter(payout=payout).first()
    if not evidence:raise Http404
    try:data=cipher(payout.gym_id,"gym.payout.receipt").decrypt(bytes(evidence.encrypted_receipt))
    except InvalidToken:raise Http404
    response=HttpResponse(data,content_type="image/jpeg")
    response["Content-Disposition"]=f'attachment; filename="payout-{payout.pk}.jpg"'
    response["Cache-Control"]="private, no-store"
    response["X-Content-Type-Options"]="nosniff"
    return response
