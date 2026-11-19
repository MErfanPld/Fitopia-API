"""Mapping and Persian naming for the public-domain exercise library (free-exercise-db).

Kept separate from the management command so it can be unit-tested.
"""
import re

SOURCE = "free-exercise-db"
SOURCE_COMMIT = "f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5"
IMAGE_BASE = f"https://cdn.jsdelivr.net/gh/yuhonas/free-exercise-db@{SOURCE_COMMIT}/exercises/"

# source muscle → (our primary group, Persian label of the specific muscle)
MUSCLES = {
    "chest": ("chest", "سینه"), "lats": ("back", "زیربغل (لت)"), "middle back": ("back", "میانهٔ پشت"),
    "lower back": ("back", "فیله کمر"), "traps": ("back", "کول (ذوزنقه‌ای)"), "shoulders": ("shoulders", "سرشانه"),
    "biceps": ("biceps", "جلو بازو"), "triceps": ("triceps", "پشت بازو"), "forearms": ("forearms", "ساعد"),
    "quadriceps": ("legs", "چهارسر ران"), "hamstrings": ("legs", "همسترینگ"), "adductors": ("legs", "نزدیک‌کننده‌های ران"),
    "abductors": ("glutes", "دورکننده‌های ران"), "glutes": ("glutes", "سرینی (باسن)"), "calves": ("calves", "ساق پا"),
    "abdominals": ("abs", "شکم"), "neck": ("neck", "گردن"),
}
MUSCLE_FA = {k: v[1] for k, v in MUSCLES.items()}
# coarse legacy muscle_group (kept for older screens)
LEGACY_GROUP = {"chest": "chest", "back": "back", "shoulders": "shoulders", "biceps": "arms", "triceps": "arms",
                "forearms": "arms", "legs": "legs", "glutes": "legs", "calves": "legs", "abs": "core",
                "neck": "other", "full_body": "full_body"}

EQUIPMENT = {
    "barbell": ("barbell", "هالتر"), "dumbbell": ("dumbbell", "دمبل"), "cable": ("cable", "سیم‌کش"),
    "machine": ("machine", "دستگاه"), "body only": ("bodyweight", "وزن بدن"), "kettlebells": ("kettlebell", "کتل‌بل"),
    "bands": ("band", "کش مقاومتی"), "medicine ball": ("medicine_ball", "توپ مدیسن‌بال"),
    "exercise ball": ("swiss_ball", "توپ سوئیسی"), "foam roll": ("foam_roller", "فوم رولر"),
    "e-z curl bar": ("ez_bar", "هالتر EZ"), "other": ("other", "سایر"), None: ("bodyweight", "وزن بدن"),
}
EQUIPMENT_FA = {v[0]: v[1] for v in EQUIPMENT.values()}

LEVEL = {"beginner": "beginner", "intermediate": "intermediate", "expert": "advanced"}

CATEGORY = {  # source category → (our category, training types)
    "strength": ("bodybuilding", ["hypertrophy", "strength"]),
    "powerlifting": ("powerlifting", ["strength"]),
    "olympic weightlifting": ("olympic", ["strength", "crossfit", "functional"]),
    "strongman": ("strongman", ["strength", "functional", "crossfit"]),
    "plyometrics": ("plyometrics", ["functional", "crossfit", "endurance"]),
    "cardio": ("cardio", ["cardio", "endurance"]),
    "stretching": ("mobility", ["mobility"]),
}
TRAINING_TYPE_FA = {"hypertrophy": "حجم (هایپرتروفی)", "strength": "قدرت", "endurance": "استقامت", "functional": "فانکشنال",
                    "crossfit": "کراسفیت", "cardio": "هوازی", "mobility": "تحرک‌پذیری", "rehab": "توانبخشی"}

# Sets × reps guidance by dominant goal (general programming guidelines, not prescriptions)
HINTS = {
    "strength": ("4-5", "3-6", 150), "hypertrophy": ("3-4", "8-12", 75), "endurance": ("2-3", "15-20", 45),
    "functional": ("3-4", "6-10", 75), "cardio": ("1", "10-20 دقیقه", 60), "mobility": ("2-3", "20-30 ثانیه", 30),
    "rehab": ("2-3", "10-15", 45),
}

# Low-load, controlled movements commonly used in rehabilitation / prehab programs
REHAB_KEYWORDS = ("band pull apart", "external rotation", "internal rotation", "face pull", "bird dog", "dead bug",
                  "glute bridge", "butt lift", "clam", "cat stretch", "pelvic tilt", "wall", "ankle circles",
                  "arm circles", "neck", "isometric", "superman", "plank", "side bridge", "hip circles",
                  "foam roll", "chin tuck", "scapular", "y-raise", "t-raise", "calf raise", "leg raise", "knee to chest")

# ── Persian naming ────────────────────────────────────────────────────────────
# Movement phrases (longest first). Order of the Persian name: movement + modifiers + equipment.
MOVES = [
    ("romanian deadlift", "ددلیفت رومانیایی"), ("stiff-legged deadlift", "ددلیفت پا صاف"), ("sumo deadlift", "ددلیفت سومو"),
    ("deadlift", "ددلیفت"), ("bench press", "پرس سینه"), ("chest press", "پرس سینه"), ("floor press", "پرس روی زمین"),
    ("military press", "پرس سرشانه نظامی"), ("shoulder press", "پرس سرشانه"), ("overhead press", "پرس بالای سر"),
    ("arnold press", "پرس آرنولدی"), ("push press", "پوش پرس"), ("leg press", "پرس پا"), ("press", "پرس"),
    ("lateral raise", "نشر جانب"), ("side lateral raise", "نشر جانب"), ("front raise", "نشر جلو"), ("rear delt raise", "نشر خم"),
    ("reverse fly", "فلای معکوس"), ("rear delt fly", "فلای معکوس"), ("flyes", "فلای"), ("flye", "فلای"), ("fly", "فلای"),
    ("calf raise", "ساق پا"), ("calf press", "ساق پا با پرس"), ("leg raise", "بالا آوردن پا"), ("knee raise", "بالا آوردن زانو"),
    ("hammer curl", "جلو بازو چکشی"), ("preacher curl", "جلو بازو لاری"), ("concentration curl", "جلو بازو تمرکزی"),
    ("leg curl", "پشت پا"), ("wrist curl", "مچ"), ("curl", "جلو بازو"), ("curls", "جلو بازو"),
    ("triceps extension", "پشت بازو"), ("tricep extension", "پشت بازو"), ("triceps pushdown", "پشت بازو سیم‌کش"),
    ("pushdown", "پشت بازو سیم‌کش"), ("skull crusher", "پشت بازو خوابیده"), ("kickback", "کیک‌بک پشت بازو"),
    ("leg extension", "جلو پا"), ("back extension", "فیله کمر"), ("hyperextension", "فیله کمر"), ("extension", "اکستنشن"),
    ("lat pulldown", "زیربغل سیم‌کش"), ("pulldown", "زیربغل سیم‌کش"), ("pull-up", "بارفیکس"), ("pullups", "بارفیکس"),
    ("chin-up", "بارفیکس دست برعکس"), ("upright row", "کول ایستاده"), ("row", "زیربغل (روئینگ)"), ("rows", "زیربغل (روئینگ)"),
    ("pullover", "پلاور"), ("shrug", "شراگ"), ("good morning", "گود مورنینگ"), ("hip thrust", "هیپ تراست"),
    ("glute bridge", "پل باسن"), ("bridge", "پل"), ("front squat", "اسکات از جلو"), ("hack squat", "هاک اسکات"),
    ("split squat", "اسکات اسپلیت"), ("squat", "اسکات"), ("squats", "اسکات"), ("lunge", "لانج"), ("lunges", "لانج"),
    ("step-up", "استپ‌آپ"), ("step up", "استپ‌آپ"), ("push-up", "شنا سوئدی"), ("push-ups", "شنا سوئدی"), ("pushups", "شنا سوئدی"),
    ("dips", "دیپ"), ("dip", "دیپ"), ("sit-up", "دراز و نشست"), ("sit-ups", "دراز و نشست"), ("crunch", "کرانچ"),
    ("crunches", "کرانچ"), ("plank", "پلانک"), ("russian twist", "چرخش روسی"), ("twist", "چرخش"), ("rollout", "رول‌اوت"),
    ("clean and jerk", "دوضرب"), ("clean and press", "کلین و پرس"), ("power clean", "پاور کلین"), ("hang clean", "هنگ کلین"),
    ("clean", "کلین"), ("snatch", "یک‌ضرب (اسنچ)"), ("jerk", "جرک"), ("swing", "سوئینگ"), ("windmill", "ویندمیل"),
    ("turkish get-up", "ترکیش گت‌آپ"), ("farmer's walk", "راه رفتن کشاورز"), ("box jump", "پرش روی جعبه"), ("jump", "پرش"),
    ("burpee", "برپی"), ("mountain climber", "کوهنورد"), ("sprint", "دوی سرعت"), ("treadmill", "تردمیل"),
    ("bicycling", "دوچرخه"), ("rowing", "پاروزنی"), ("jogging", "دویدن آرام"), ("running", "دویدن"),
    ("battling ropes", "طناب نبرد"), ("side bend", "خم شدن جانبی"), ("side bends", "خم شدن جانبی"),
    ("external rotation", "چرخش خارجی"), ("internal rotation", "چرخش داخلی"), ("rotation", "چرخش"), ("deltoid raise", "نشر سرشانه"), ("raise", "نشر"), ("raises", "نشر"), ("hold", "نگه‌داشتن ایستا"),
    ("walk", "راه رفتن"), ("throw", "پرتاب"), ("slam", "کوبیدن"), ("thruster", "تراستر"), ("lift", "بلند کردن"),
    ("stretch", "کشش"), ("circles", "چرخش دایره‌ای"), ("crossover", "کراس‌اوور"), ("face pull", "فیس‌پول"),
    ("pull through", "پول‌تروو"), ("good mornings", "گود مورنینگ"), ("sled push", "هل دادن سورتمه"), ("sled drag", "کشیدن سورتمه"),
]
MODS = [
    ("incline", "شیب مثبت"), ("decline", "شیب منفی"), ("seated", "نشسته"), ("standing", "ایستاده"), ("lying", "خوابیده"),
    ("one-arm", "تک‌دست"), ("single-arm", "تک‌دست"), ("one arm", "تک‌دست"), ("single-leg", "تک‌پا"), ("one-legged", "تک‌پا"),
    ("alternating", "متناوب"), ("alternate", "متناوب"), ("reverse", "معکوس"), ("close-grip", "دست جمع"),
    ("wide-grip", "دست باز"), ("kneeling", "زانو زده"), ("bent-over", "خم"), ("bent over", "خم"), ("overhead", "بالای سر"),
    ("behind the neck", "پشت گردن"), ("sumo", "سومو"), ("weighted", "با وزنه اضافه"), ("isometric", "ایزومتریک"),
    ("hammer", "چکشی"), ("preacher", "لاری"), ("concentration", "تمرکزی"), ("oblique", "مورب"), ("scapular", "کتف"),
    ("power", "پاور"), ("split", "اسپلیت"), ("hang", "از حالت آویزان"), ("deficit", "دفیسیت"), ("pause", "مکث‌دار"),
    ("close", "دست جمع"), ("wide", "دست باز"), ("high-pulley", "قرقرهٔ بالا"), ("low-pulley", "قرقرهٔ پایین"),
    ("lateral", "جانبی"), ("box", "روی جعبه"), ("chains", "با زنجیر"), ("suspended", "معلق (TRX)"),
    ("flat", "صاف"), ("walking", "راه‌رونده"), ("jumping", "پرشی"), ("side", "جانبی"), ("rear", "عقب"), ("front", "جلو"),
]
EQUIP_WORDS = [
    ("smith machine", "اسمیت"), ("e-z bar", "هالتر EZ"), ("ez-bar", "هالتر EZ"), ("medicine ball", "توپ مدیسن‌بال"),
    ("exercise ball", "توپ سوئیسی"), ("stability ball", "توپ سوئیسی"), ("kettlebell", "کتل‌بل"), ("barbell", "هالتر"),
    ("dumbbell", "دمبل"), ("cable", "سیم‌کش"), ("machine", "دستگاه"), ("leverage", "دستگاه"), ("bands", "کش"),
    ("band", "کش"), ("rope", "طناب"), ("plate", "صفحهٔ وزنه"), ("trap bar", "هالتر شش‌ضلعی"), ("foam roll", "فوم رولر"),
]
OVERRIDES = {
    "Barbell Bench Press - Medium Grip": "پرس سینه هالتر", "Dumbbell Bench Press": "پرس سینه دمبل",
    "Barbell Incline Bench Press - Medium Grip": "پرس بالا سینه هالتر", "Incline Dumbbell Press": "پرس بالا سینه دمبل",
    "Decline Barbell Bench Press": "پرس زیر سینه هالتر", "Barbell Squat": "اسکات هالتر", "Barbell Full Squat": "اسکات کامل هالتر",
    "Barbell Deadlift": "ددلیفت هالتر", "Wide-Grip Lat Pulldown": "زیربغل سیم‌کش دست باز", "Pullups": "بارفیکس",
    "Chin-Up": "بارفیکس دست برعکس", "Bent Over Barbell Row": "زیربغل هالتر خم", "Seated Cable Rows": "زیربغل قایقی سیم‌کش",
    "Standing Military Press": "پرس سرشانه نظامی ایستاده", "Side Lateral Raise": "نشر جانب دمبل",
    "Barbell Curl": "جلو بازو هالتر", "Dumbbell Bicep Curl": "جلو بازو دمبل", "Hammer Curls": "جلو بازو چکشی دمبل",
    "Triceps Pushdown": "پشت بازو سیم‌کش", "Dips - Triceps Version": "دیپ پشت بازو", "Dips - Chest Version": "دیپ سینه",
    "Leg Press": "پرس پا دستگاه", "Leg Extensions": "جلو پا دستگاه", "Lying Leg Curls": "پشت پا خوابیده دستگاه",
    "Standing Calf Raises": "ساق پا ایستاده", "Seated Calf Raise": "ساق پا نشسته", "Pushups": "شنا سوئدی",
    "Plank": "پلانک", "Crunches": "کرانچ شکم", "Romanian Deadlift": "ددلیفت رومانیایی", "Barbell Hip Thrust": "هیپ تراست هالتر",
    "Dumbbell Flyes": "قفسه سینه دمبل", "Cable Crossover": "کراس‌اوور سیم‌کش", "Barbell Shrug": "شراگ هالتر",
    "Face Pull": "فیس‌پول سیم‌کش", "Kettlebell One-Legged Deadlift": "ددلیفت تک‌پا کتل‌بل", "Burpee": "برپی",
    "Mountain Climbers": "کوهنورد", "Jogging, Treadmill": "دویدن آرام روی تردمیل", "Bicycling, Stationary": "دوچرخهٔ ثابت",
    "Rowing, Stationary": "پاروزنی ثابت",
}


def _find(text, table):
    for en, fa in sorted(table, key=lambda x: -len(x[0])):
        if re.search(r"(?<![a-z])" + re.escape(en) + r"(?![a-z])", text):
            return en, fa
    return None


def persian_name(name_en: str) -> str:
    """Persian name built from the glossary; '' when the movement itself is not recognised."""
    if name_en in OVERRIDES:
        return OVERRIDES[name_en]
    text = name_en.lower().replace("–", "-")
    move = _find(text, MOVES)
    if not move:
        return ""
    rest = text.replace(move[0], " ")
    mods, seen = [], set()
    for en, fa in sorted(MODS, key=lambda x: -len(x[0])):
        if re.search(r"(?<![a-z])" + re.escape(en) + r"(?![a-z])", rest) and fa not in seen:
            mods.append(fa); seen.add(fa); rest = rest.replace(en, " ")
    eq = _find(rest, EQUIP_WORDS)
    parts = [move[1], *mods]
    if eq and eq[1] not in move[1]:
        parts.append(eq[1])
    return " ".join(parts)


def map_record(rec: dict) -> dict:
    """free-exercise-db record → Exercise field values (global library row)."""
    prim = rec.get("primaryMuscles") or []
    groups = {MUSCLES[m][0] for m in prim if m in MUSCLES}
    primary = "full_body" if len(groups) > 1 and rec.get("mechanic") == "compound" and len(prim) > 2 else (MUSCLES[prim[0]][0] if prim and prim[0] in MUSCLES else "full_body")
    equip_key, equip_fa = EQUIPMENT.get(rec.get("equipment"), ("other", "سایر"))
    category, types = CATEGORY.get(rec.get("category"), ("functional", ["functional"]))
    types = list(types)
    if rec.get("category") == "strength" and rec.get("mechanic") == "isolation":
        types = ["hypertrophy", "endurance"]
    if equip_key in ("kettlebell", "medicine_ball") and "functional" not in types:
        types.append("functional")
    low = rec["name"].lower()
    level = LEVEL.get(rec.get("level"), "beginner")
    if level == "beginner" and (any(k in low for k in REHAB_KEYWORDS) or (category == "mobility")):
        types.append("rehab")
    s, r, rest = HINTS[types[0]]
    tags = sorted({*types, category, equip_key, primary, level})
    return {
        "name": rec["name"], "name_en": rec["name"], "name_fa": persian_name(rec["name"]),
        "muscle_group": "cardio" if category == "cardio" else LEGACY_GROUP.get(primary, "other"),
        "primary_muscle": primary, "target_muscles": [MUSCLE_FA.get(m, m) for m in prim],
        "secondary_muscles": [MUSCLE_FA.get(m, m) for m in rec.get("secondaryMuscles") or []],
        "equipment": equip_fa, "equipment_key": equip_key, "category": category, "training_types": types,
        "level": level, "mechanic": rec.get("mechanic") or "", "force": rec.get("force") or "",
        "steps": rec.get("instructions") or [], "instructions": "\n".join(rec.get("instructions") or []),
        "images": [IMAGE_BASE + p for p in rec.get("images") or []], "tags": tags,
        "sets_hint": s, "reps_hint": r, "rest_hint": rest,
        "source": SOURCE, "source_id": rec["id"], "is_public": True,
    }
