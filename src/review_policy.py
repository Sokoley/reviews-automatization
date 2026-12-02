"""Правила обработки особых типов отзывов."""

from __future__ import annotations

import re

APPLICATION_MARKERS = (
    "после замен",
    "после залив",
    "после примен",
    "после использ",
    "залил",
    "залили",
    "залива",
    "залит",
    "использовал",
    "использовали",
    "применил",
    "применили",
    "по итогу",
    "в результате",
    "через ",
    "км",
    "пробег",
    "вскрыл",
    "вскрыли",
    "попробовал",
    "попробовали",
    "пробовал",
    "пробовали",
    "пользовал",
    "пользовались",
)

POST_USE_DISSATISFACTION_MARKERS = (
    "не понравил",
    "не понравилось",
    "разочар",
    "не оправдал",
    "больше не куплю",
    "не куплю больше",
    "не буду покупать",
    "больше не возьму",
    "зря купил",
    "жale что купил",
    "не рекомендую",
    "не помог",
    "не работает",
    "работа",
    "нет эффекта",
    "малая эффектив",
    "низкая эффектив",
    "высокий расход",
    "большой расход",
    "жрет",
    "угар",
)

PRE_USE_ISSUE_MARKERS = (
    "упаков",
    "пomят",
    "помят",
    "поврежд",
    "достав",
    "пришл",
    "получил",
    "не тот товар",
    "перепут",
    "бракован",
    "не комплект",
    "нет колпач",
    "протекл",
    "недокомплект",
    "не хват",
)

PERFORMANCE_MARKERS = (
    "расход",
    "эффект",
    "эффектив",
    "не помог",
    "не работает",
    "угар",
    "жрет",
    "результат",
)

RETURN_SUGGESTION_PATTERNS = (
    r"оформ\w*\s+возврат",
    r"возврат\s+через",
    r"вернут\w*\s+товар",
    r"вернут\w*\s+через",
    r"можете\s+вернут",
    r"можно\s+вернут",
    r"рекомендуем\s+вернут",
)

SEVERE_FAILURE_MARKERS = (
    "полом",
    "сломал",
    "застучал",
    "застучали",
    "прогорел",
    "прогорели",
    "заглох",
    "заклинил",
    "заклинило",
    "клин ",
    " клин",
    "провернул",
    "отказал",
    "вышел из строя",
    "вывел из строя",
    "капремонт",
    "капитальн",
    "развал",
    "завыл",
)

COMPONENT_MARKERS = (
    "двигател",
    "мотор",
    "гбц",
    "клапан",
    "гидрик",
    "гидрокomp",
    "гидрокомп",
    "коробк",
    "акпп",
    "dsg",
    "cvt",
    "редуктор",
    "компрессор",
    "турбин",
    "насос",
    "генератор",
    "стартер",
    "форсунк",
    "цилиндр",
    "вкладыш",
    "порш",
    "коленвал",
    "распред",
    "агрегат",
    "узл",
    "подшипник",
    "трансмисс",
    "сцеплен",
)

REPAIR_COST_MARKERS = (
    "ремонт",
    "затрат",
    "ушло ",
    "потратил",
    "обошел",
    "стоимость",
    "убыт",
    "ущерб",
    "кто ответит",
    "кто компенс",
    "в суд",
    "замена ",
)

MAJOR_COMPONENT_REPAIR_MARKERS = (
    "замена гбц",
    "замена двиг",
    "замена короб",
    "замена голов",
    "замена мотор",
    "капремонт",
    "капитальн",
    "ремонт двиг",
    "ремонт гбц",
    "срезан болт",
    "срезанный болт",
    "сорван болт",
    "сорванн болт",
    "обломал болт",
    "обломан болт",
)

PRODUCT_DEFECT_ONLY = (
    "выдвижной механизм",
    "трубк",
    "карандаш",
    "кнопк",
    "распыл",
    "колпач",
    "упаков",
    "флакон",
    "тюбик",
    "баллон",
    "крышк",
    "дозатор",
)


def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
    return any(marker in text for marker in markers)


def requires_chat_redirect(review: str) -> bool:
    """Резко негативный эффект: поломка, клин, большие затраты на ремонт."""
    text = review.lower().replace("ё", "е")
    if not text.strip():
        return False

    if _is_product_defect_only(text):
        return False

    if _has_severe_failure_with_context(text):
        return True

    if _mentions_large_repair_costs(text):
        return True

    if _mentions_major_component_repair(text):
        return True

    return False


def mentions_component_damage(review: str) -> bool:
    """Сохранено для обратной совместимости."""
    return requires_chat_redirect(review)


def _has_severe_failure_with_context(text: str) -> bool:
    has_severe = _contains_any(text, SEVERE_FAILURE_MARKERS) or _has_strong_failure(text)
    if not has_severe:
        return False

    has_component = _contains_any(text, COMPONENT_MARKERS)
    has_application = _contains_any(text, APPLICATION_MARKERS)
    has_seizing = any(
        marker in text for marker in ("заклинил", "заклинило", "клин ", " клин")
    )

    if has_seizing and (has_component or has_application):
        return True

    if has_component and (has_application or _has_strong_failure(text)):
        return True

    return False


def _mentions_large_repair_costs(text: str) -> bool:
    if not _contains_any(text, REPAIR_COST_MARKERS):
        return False

    if re.search(r"\d[\d\s]{2,}\s*(?:руб|₽|тыс)", text):
        return True

    large_cost_phrases = (
        "больш",
        "дорог",
        "десятк",
        "сот тысяч",
        "капремонт",
        "капитальн",
        "кто ответит",
        "кто компенс",
    )
    if _contains_any(text, large_cost_phrases):
        return True

    return _has_severe_failure_with_context(text) or _contains_any(
        text, APPLICATION_MARKERS
    )


def _mentions_major_component_repair(text: str) -> bool:
    if _contains_any(text, MAJOR_COMPONENT_REPAIR_MARKERS):
        return True

    has_component = _contains_any(text, COMPONENT_MARKERS)
    has_repair_action = any(
        marker in text
        for marker in (
            "замен",
            "ремонт",
            "срезан",
            "сорван",
            "облом",
            "поврежд",
            "итог",
        )
    )
    return has_component and has_repair_action


def _has_strong_failure(text: str) -> bool:
    strong_patterns = (
        r"застучал\w*\s+\w*\s*двиг",
        r"прогорел\w*\s+\w*\s*клап",
        r"заглох",
        r"коробк\w*\s+встал",
        r"коробк\w*\s+завыл",
        r"коробк\w*\s+развал",
        r"развал\w*",
        r"вкладыш\w*\s+проверн",
        r"цилиндр\w*\s+отказ",
        r"заклинил\w*\s+\w*\s*двиг",
        r"срезан\w*\s+болт",
        r"сорван\w*\s+болт",
        r"замен\w*\s+гбц",
    )
    return any(re.search(pattern, text) for pattern in strong_patterns)


def _is_product_defect_only(text: str) -> bool:
    if not _contains_any(text, PRODUCT_DEFECT_ONLY):
        return False
    return not _contains_any(text, COMPONENT_MARKERS)


def _normalize_text(text: str) -> str:
    return text.lower().replace("ё", "е")


# Ответ утверждает действие покупателя → в отзыве должны быть подтверждающие слова.
ANSWER_BUYER_ACTION_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"отказал\w*", ("отказ",)),
    (r"оформили\s+возврат", ("возврат", "верну")),
    (r"вернули\s+товар", ("верну", "возврат")),
    (r"забрали\s+товар", ("забра", "получил", "получили", "з забра")),
)


def answer_assumes_unstated_actions(review: str, answer: str) -> bool:
    """Ответ приписывает покупателю действия, которых нет в отзыве."""
    review_norm = _normalize_text(review)
    answer_norm = _normalize_text(answer)

    for answer_pattern, review_keywords in ANSWER_BUYER_ACTION_CHECKS:
        if not re.search(answer_pattern, answer_norm):
            continue
        if any(keyword in review_norm for keyword in review_keywords):
            continue
        return True
    return False


# Если в ответе есть эти темы, в отзыве должны быть подтверждающие слова.
ANSWER_TOPIC_REQUIREMENTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("расход масл", "угар", "расхода масла", "долив масл"),
        ("расход", "угар", "долив", "жрет", "подъеда", "уходит", "утек", "пролил"),
    ),
    (
        ("цилиндропоршнев", "состояние двигателя", "гидрокomp", "гидрик", "вязкост"),
        ("двигател", "мотор", "гидрик", "расход", "угар", "вязкост", "долив"),
    ),
    (
        ("нет эффекта", "не помог", "не дал эффект"),
        ("эффект", "не помог", "не работает", "результат", "не помогает"),
    ),
    (
        ("упаковк", "транспортиров", "поврежден"),
        ("упаков", "помят", "вскрыт", "коробк", "достав", "мят", "порван"),
    ),
)

# Только явное несовпадение позиции. Короткие куски «не та», «марк», «бренд», «перепут»
# ловят обычные фразы: «не так», «маркетинг», «брендов», «запах не перепутаешь».
WRONG_PRODUCT_REVIEW_PATTERNS = (
    r"не\s+тот\s+товар",
    r"не\s+та\s+марк",
    r"не\s+той\s+марк",
    r"не\s+тот\s+бренд",
    r"друг(?:ой|ая|ое|ие)\s+товар",
    r"перепутал\w*",
    r"перепутан\w*",
    r"пришл\w*\s+не\s+то\b",
    r"пришл\w*\s+не\s+тот\b",
    r"пришл\w*\s+не\s+та\s+",
    r"не\s+то\s+пришл",
    r"не\s+та\s+позици",
    r"не\s+тот\s+артикул",
    r"не\s+та\s+иарк",
    r"не\s+той\s+иарк",
)

SHORT_WRONG_PRODUCT_REVIEWS = frozenset(
    {"не тот", "не то", "не та", "не той", "не те"}
)


def review_about_wrong_product(review: str) -> bool:
    text = _normalize_text(review)
    if "не тот тип" in text:
        return False

    compact = re.sub(r"[^\w\s]", " ", text)
    compact = re.sub(r"\s+", " ", compact).strip()
    if compact in SHORT_WRONG_PRODUCT_REVIEWS:
        return True

    return any(re.search(pattern, text) for pattern in WRONG_PRODUCT_REVIEW_PATTERNS)


WRONG_APPLICATION_REVIEW_MARKERS = (
    "не то пальто",
    "не подходит",
    "не для авто",
    "для авто не",
    "не для машин",
    "не для авт",
    "не предназнач",
    "не рассчитан",
    "не тот тип",
    "не та смазк",
    "не то масл",
    "не для эт",
)

WRONG_APPLICATION_CONTEXT_MARKERS = (
    "авто",
    "машин",
    "автомоб",
    "двигател",
    "мотор",
    "коробк",
    "узл",
    "механизм",
    "нагруз",
    "тает",
    "тает быстр",
    "не держ",
    "жидк",
    "густ",
    "консистенц",
    "вязкост",
    "смазк",
    "крем",
)

GENERAL_PURPOSE_PRODUCT_MARKERS = (
    "silicot",
    "силикot",
    "силикот",
    "универсальн",
    "многоцелев",
    "валera",
    "валера",
    "berёzka",
    "berezka",
    "берёzka",
    "березka",
)


def review_about_wrong_application(review: str) -> bool:
    """Продукт не подошёл для задачи/узла, а не перепутали при доставке."""
    text = _normalize_text(review)
    if review_about_wrong_product(review):
        return False
    if not _contains_any(text, WRONG_APPLICATION_REVIEW_MARKERS):
        return False
    if "не то пальто" in text:
        return True
    if _contains_any(text, WRONG_APPLICATION_CONTEXT_MARKERS):
        return True
    return "не подходит" in text


def is_general_purpose_product(product_name: str | None) -> bool:
    text = _normalize_text(product_name)
    return bool(text) and _contains_any(text, GENERAL_PURPOSE_PRODUCT_MARKERS)


def review_indicates_product_used(review: str) -> bool:
    """Покупатель уже использовал или опробовал продукт — возврат обычно невозможен."""
    text = _normalize_text(review)
    if not text.strip():
        return False

    if _contains_any(text, APPLICATION_MARKERS):
        return True

    if not _contains_any(text, POST_USE_DISSATISFACTION_MARKERS):
        return False

    if _contains_any(text, PRE_USE_ISSUE_MARKERS) and not _contains_any(
        text, PERFORMANCE_MARKERS
    ):
        return False

    return True


def answer_suggests_return(answer: str) -> bool:
    answer_norm = _normalize_text(answer)
    return any(re.search(pattern, answer_norm) for pattern in RETURN_SUGGESTION_PATTERNS)


def answer_suggests_unavailable_return(review: str, answer: str) -> bool:
    """Ответ предлагает возврат, хотя товар уже использован."""
    return review_indicates_product_used(review) and answer_suggests_return(answer)


DAMAGE_REDIRECT_ANSWER_PATTERNS = (
    r"сожале\w*.*после",
    r"сожале\w*.*полом",
    r"сожале\w*.*случ",
    r"приносим\s+извин",
    r"извин\w*.*полом",
    r"извин\w*.*случ",
    r"извин\w*.*произош",
    r"после\s+(?:использ|примен|залив)",
    r"в\s+результате\s+примен",
    r"из-за\s+(?:наш|примен|использ|масл|продукт|средств)",
    r"при\s+использован\w*\s+(?:наш|продукт|масл|средств)",
    r"привел\w*\s+к\s+полом",
    r"привел\w*\s+к\s+(?:клин|выход)",
    r"стало\s+причин",
    r"наш\w*\s+(?:продукт|масл|средств)\w*.*(?:полом|слом|клин|застуч|развал|вышел\s+из\s+строя)",
    r"(?:полом|слом|клин|застуч|развал).*(?:наш|продукт|масл|средств)",
)


def answer_inappropriate_for_damage_redirect(review: str, answer: str) -> bool:
    """Ответ признаёт связь продукта с поломкой или извиняется за ущерб."""
    if not requires_chat_redirect(review):
        return False

    answer_norm = _normalize_text(answer)
    return any(re.search(pattern, answer_norm) for pattern in DAMAGE_REDIRECT_ANSWER_PATTERNS)


def answer_uses_forbidden_handoff_phrases(answer: str) -> bool:
    answer_norm = _normalize_text(answer)
    forbidden = (
        "передадим данн",
        "передадим информац",
        "передадим команд",
        "передадим в команд",
        "передадим специалист",
        "передадим в науч",
        "передадим замечан",
        "обязательно учт",
        "учтем ваш",
        "учтём ваш",
    )
    return any(phrase in answer_norm for phrase in forbidden)


def answer_introduces_unrelated_topics(review: str, answer: str) -> bool:
    """Ответ уводит разговор на тему, о которой покупатель не писал."""
    review_norm = _normalize_text(review)
    answer_norm = _normalize_text(answer)

    for answer_markers, review_markers in ANSWER_TOPIC_REQUIREMENTS:
        if not any(marker in answer_norm for marker in answer_markers):
            continue
        if any(marker in review_norm for marker in review_markers):
            continue
        return True

    if review_about_wrong_product(review):
        wrong_product_answer_markers = (
            "расход масл",
            "угар",
            "двигател",
            "цилиндропоршнев",
            "вязкост",
            "нет эффекта",
            "не помог",
        )
        if any(marker in answer_norm for marker in wrong_product_answer_markers):
            return True

    return False


_WRONG_PRODUCT_ANSWER_PATTERNS = (
    r"не\s+тот\s+товар",
    r"заказанной\s+позиции",
    r"сборк\w*\s+заказа",
    r"фото\s+товара\s+и\s+упаковки",
)


def answer_uses_wrong_product_script(review: str, answer: str) -> bool:
    """Шаблон «пришёл не тот товар» в отзыве про другое."""
    if review_about_wrong_product(review):
        return False
    answer_norm = _normalize_text(answer)
    return any(re.search(pattern, answer_norm) for pattern in _WRONG_PRODUCT_ANSWER_PATTERNS)


_PRAISE_ANSWER_MARKERS = (
    "понравил",
    "приятного использования",
    "высокую оценку",
    "благодар",
    "спасибо за",
    "оценка очень важна",
    "рады, что",
    "рады что",
    "превосходить ваши ожидания",
)

_COAGULATION_REVIEW_MARKERS = ("свернул", "сгустк", "эмульс")
_COAGULATION_NORMAL_MARKERS = (
    "вымыт",
    "взвес",
    "это связан",
    "возможн образован",
    "штатная работ",
    "нормальная работ",
)
_UNMENTIONED_PRODUCT_MARKERS = ("валера", "silicot", "силикот", "раскоксов")


def normalize_review_for_search(review: str) -> str:
    """Чинит частые опечатки, чтобы поиск шёл по смыслу, а не по буквам."""
    return re.sub(r"(?i)\bка+кс\w*\b", "коксуется", review)


def review_has_no_claim(review: str) -> bool:
    return len(re.findall(r"[а-яёa-z]", review.lower())) < 3


_VAGUE_REVIEW_TOKENS = frozenset(
    {
        "норм",
        "норма",
        "нормально",
        "нормас",
        "ок",
        "окей",
        "хорошо",
        "ничего",
        "ниче",
        "средне",
        "сойдет",
        "пойдет",
        "обычно",
        "масло",
        "ладно",
        "годится",
        "удовл",
        "удовлетворительно",
    }
)

_COMPLAINT_HINTS = (
    "не ",
    "плох",
    "слаб",
    "ужас",
    "брак",
    "теч",
    "воня",
    "запах",
    "передума",
    "верну",
    "обман",
    "развод",
    "дорого",
    "шум",
    "стук",
    "расход",
    "сгуст",
    "сверн",
    "кокс",
    "какс",
    "работ",
    "аналог",
    "упаков",
    "крыш",
    "достав",
    "пришл",
    "слом",
    "полом",
)


def review_has_no_concrete_complaint(review: str) -> bool:
    """В отзыве нет названной претензии: точка, «норм», «масло как масло»."""
    if review_has_no_claim(review):
        return True
    text = _normalize_text(review)
    if any(hint in text for hint in _COMPLAINT_HINTS):
        return False
    from src.similarity import tokenize_meaningful

    tokens = tokenize_meaningful(review)
    if not tokens:
        return True
    return len(text) <= 80 and tokens <= _VAGUE_REVIEW_TOKENS


def answer_mentions_loyalty(answer: str) -> bool:
    return "лояльн" in _normalize_text(answer)


def answer_is_praise_template(answer: str) -> bool:
    answer_norm = _normalize_text(answer)
    return any(marker in answer_norm for marker in _PRAISE_ANSWER_MARKERS)


def answer_reframes_coagulation(review: str, answer: str) -> bool:
    """«Свернулось сгустками» — не штатное вымывание отложений."""
    review_norm = _normalize_text(review)
    if not any(marker in review_norm for marker in _COAGULATION_REVIEW_MARKERS):
        return False
    if any(marker in review_norm for marker in ("отмыл", "промыл", "вымыл")):
        return False
    answer_norm = _normalize_text(answer)
    return any(_affirms(answer_norm, marker) for marker in _COAGULATION_NORMAL_MARKERS)


def _affirms(text: str, marker: str) -> bool:
    for match in re.finditer(re.escape(marker), text):
        prefix = text[max(0, match.start() - 16) : match.start()]
        if re.search(r"(?:^|\s)не\s+$", prefix):
            continue
        return True
    return False


def answer_names_unmentioned_product(
    review: str,
    answer: str,
    product_name: str | None = None,
) -> bool:
    blob = _normalize_text(f"{review}\n{product_name or ''}")
    answer_norm = _normalize_text(answer)
    return any(
        marker in answer_norm and marker not in blob
        for marker in _UNMENTIONED_PRODUCT_MARKERS
    )


def answer_is_too_thin(answer: str) -> bool:
    body = re.sub(r"здравствуйте\s*!", "", answer, flags=re.IGNORECASE)
    body = re.sub(
        r"(?i)с\s+уважением\s*,?\s*(?:команда(?:\s+компании)?\s+|компания\s+)?вмпавто\s*[.!]?",
        "",
        body,
    )
    body = re.sub(r"\s+", "", body)
    return len(body) < 40


def answer_is_inconsistent_with_review(
    review: str,
    answer: str,
    rating: int | None = None,
    product_name: str | None = None,
) -> bool:
    return (
        answer_assumes_unstated_actions(review, answer)
        or answer_introduces_unrelated_topics(review, answer)
        or answer_suggests_unavailable_return(review, answer)
        or answer_inappropriate_for_damage_redirect(review, answer)
        or answer_uses_forbidden_handoff_phrases(answer)
        or answer_uses_wrong_product_script(review, answer)
        or answer_reframes_coagulation(review, answer)
        or answer_names_unmentioned_product(review, answer, product_name)
        or answer_is_too_thin(answer)
        or answer_mentions_loyalty(answer)
        or (rating is not None and rating <= 3 and answer_is_praise_template(answer))
    )
