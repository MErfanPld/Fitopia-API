"""Iranian bank detection from the card number (BIN = first 6 digits) and card validation."""

# BIN → (code, Persian name). Card colours live in the frontends (keyed by code).
BINS = {
    "603799": ("melli", "بانک ملی"), "589210": ("sepah", "بانک سپه"), "627648": ("tosee_saderat", "بانک توسعه صادرات"),
    "207177": ("tosee_saderat", "بانک توسعه صادرات"), "627961": ("sanat_madan", "بانک صنعت و معدن"),
    "603770": ("keshavarzi", "بانک کشاورزی"), "639217": ("keshavarzi", "بانک کشاورزی"), "628023": ("maskan", "بانک مسکن"),
    "627760": ("post", "پست‌بانک"), "502908": ("tosee_taavon", "بانک توسعه تعاون"), "627412": ("eghtesad_novin", "بانک اقتصاد نوین"),
    "622106": ("parsian", "بانک پارسیان"), "639194": ("parsian", "بانک پارسیان"), "627884": ("parsian", "بانک پارسیان"),
    "502229": ("pasargad", "بانک پاسارگاد"), "639347": ("pasargad", "بانک پاسارگاد"), "627488": ("karafarin", "بانک کارآفرین"),
    "502910": ("karafarin", "بانک کارآفرین"), "621986": ("saman", "بانک سامان"), "639346": ("sina", "بانک سینا"),
    "639607": ("sarmayeh", "بانک سرمایه"), "636214": ("ayandeh", "بانک آینده"), "502806": ("shahr", "بانک شهر"),
    "504706": ("shahr", "بانک شهر"), "502938": ("dey", "بانک دی"), "603769": ("saderat", "بانک صادرات"),
    "610433": ("mellat", "بانک ملت"), "991975": ("mellat", "بانک ملت"), "627353": ("tejarat", "بانک تجارت"),
    "585983": ("tejarat", "بانک تجارت"), "589463": ("refah", "بانک رفاه"), "627381": ("ansar", "بانک انصار"),
    "505785": ("iran_zamin", "بانک ایران‌زمین"), "504172": ("resalat", "بانک قرض‌الحسنه رسالت"),
    "606373": ("mehr_iran", "بانک قرض‌الحسنه مهر ایران"), "505416": ("gardeshgari", "بانک گردشگری"),
    "636949": ("hekmat", "بانک حکمت ایرانیان"), "505801": ("kosar", "مؤسسه کوثر"), "606256": ("melal", "مؤسسه ملل"),
    "507677": ("noor", "مؤسسه نور"), "628157": ("tosee", "مؤسسه توسعه"), "636795": ("markazi", "بانک مرکزی"),
    "585947": ("khavarmianeh", "بانک خاورمیانه"), "581874": ("iran_venezuela", "بانک ایران و ونزوئلا"),
}


def detect_bank(card_number: str):
    digits = "".join(ch for ch in str(card_number or "") if ch.isdigit())
    hit = BINS.get(digits[:6])
    if hit:
        return {"code": hit[0], "name": hit[1]}
    # fallback on the first 4 digits (unique prefixes only)
    four = {b[:4] for b in BINS}
    matches = {v for b, v in BINS.items() if b[:4] == digits[:4]} if digits[:4] in four else set()
    if len(matches) == 1:
        code, name = matches.pop()
        return {"code": code, "name": name}
    return {"code": "", "name": "بانک نامشخص"}


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def normalize_card(value: str) -> str:
    fa = "۰۱۲۳۴۵۶۷۸۹"
    ar = "٠١٢٣٤٥٦٧٨٩"
    s = "".join(str(fa.index(c)) if c in fa else str(ar.index(c)) if c in ar else c for c in str(value or ""))
    return "".join(ch for ch in s if ch.isdigit())


def mask(card_number: str) -> str:
    d = card_number or ""
    return f"{d[:4]}-{d[4:6]}**-****-{d[-4:]}" if len(d) == 16 else d
