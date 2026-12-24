# -*- coding: utf-8 -*-
"""مقطع و رشته‌ی کاربر. مرکز آزمون و پروفایل هر دو از همین فهرست استفاده می‌کنند.

کلیدها در دیتابیس ذخیره می‌شوند: عنوان‌ها را می‌توان عوض کرد، ولی کلیدها را هرگز.
"""

LEVELS = {"school": "دانش‌آموز", "university": "دانشجو"}
OTHER = "other"

# رشته‌های دانشجویی به‌صورت دسته‌بندی‌شده تا کیبورد تلگرام خلوت بماند
UNIVERSITY_GROUPS = {
    "med": ("🩺 علوم پزشکی", {
        "medicine": "پزشکی", "dentistry": "دندان‌پزشکی", "pharmacy": "داروسازی", "nursing": "پرستاری",
        "midwifery": "مامایی", "lab": "علوم آزمایشگاهی", "physiotherapy": "فیزیوتراپی",
        "occupational": "کاردرمانی", "speech": "گفتاردرمانی", "audiology": "شنوایی‌شناسی",
        "optometry": "بینایی‌سنجی", "prosthetics": "اعضای مصنوعی", "surgical_tech": "اتاق عمل",
        "anesthesia": "هوشبری", "emergency": "فوریت‌های پزشکی", "radiology": "تکنولوژی پرتوشناسی",
        "public_health": "بهداشت عمومی", "env_health": "بهداشت محیط", "occ_health": "بهداشت حرفه‌ای",
        "nutrition": "علوم تغذیه", "health_it": "فناوری اطلاعات سلامت",
        "health_mgmt": "مدیریت خدمات درمانی", "med_library": "کتابداری پزشکی",
    }),
    "eng": ("⚙️ فنی و مهندسی", {
        "computer_eng": "مهندسی کامپیوتر", "electrical_eng": "مهندسی برق", "mechanical_eng": "مهندسی مکانیک",
        "civil_eng": "مهندسی عمران", "industrial_eng": "مهندسی صنایع", "chemical_eng": "مهندسی شیمی",
        "biomedical_eng": "مهندسی پزشکی", "materials_eng": "مهندسی مواد", "architecture": "معماری",
        "engineering": "سایر مهندسی‌ها",
    }),
    "sci": ("🔬 علوم پایه", {
        "mathematics": "ریاضی", "statistics": "آمار", "computer_science": "علوم کامپیوتر",
        "physics": "فیزیک", "chemistry": "شیمی", "biology": "زیست‌شناسی",
        "cell_molecular": "سلولی و مولکولی", "biotech": "زیست‌فناوری", "geology": "زمین‌شناسی",
        "basic_sciences": "سایر علوم پایه",
    }),
    "hum": ("📖 علوم انسانی", {
        "law": "حقوق", "psychology": "روان‌شناسی", "management": "مدیریت", "accounting": "حسابداری",
        "economics": "اقتصاد", "education_sci": "علوم تربیتی", "literature": "ادبیات فارسی",
        "foreign_lang": "زبان‌های خارجی", "sociology": "علوم اجتماعی", "political": "علوم سیاسی",
        "social": "سایر علوم انسانی",
    }),
    "art": ("🎨 هنر", {
        "graphic": "گرافیک", "visual_arts": "هنرهای تجسمی", "music": "موسیقی",
        "cinema_theater": "سینما و تئاتر", "industrial_design": "طراحی صنعتی", "arts": "سایر رشته‌های هنر",
    }),
    "agri": ("🌱 کشاورزی و دامپزشکی", {
        "veterinary": "دامپزشکی", "agriculture": "مهندسی کشاورزی", "natural_res": "منابع طبیعی",
        "food_science": "علوم و صنایع غذایی",
    }),
}

MAJORS = {
    "school": {
        "experimental": "علوم تجربی", "math": "ریاضی و فیزیک", "humanities": "علوم انسانی",
        "art": "هنر", "languages": "زبان‌های خارجی", "technical": "فنی‌وحرفه‌ای", "kardanesh": "کاردانش",
    },
    "university": {k: v for _, majors in UNIVERSITY_GROUPS.values() for k, v in majors.items()},
}


def group_of(major_key: str) -> str:
    """کلید دسته‌ی رشته‌ی دانشجویی؛ برای دانش‌آموز و «سایر» خالی."""
    return next((g for g, (_, majors) in UNIVERSITY_GROUPS.items() if major_key in majors), "")


def title(level: str, major_key: str, custom: str = "") -> str:
    """عنوان رشته؛ برای «سایر» همان متنی که کاربر نوشته."""
    return MAJORS.get(level, {}).get(major_key) or custom
