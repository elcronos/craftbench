"""Normalise user-entered phone numbers to E.164."""


def normalize_phone(raw, default_region="US"):
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None

    has_plus = text.startswith("+")
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return None

    if has_plus:
        if not 8 <= len(digits) <= 15:
            return None
        return "+" + digits

    if default_region == "US":
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        if len(digits) != 10:
            return None
        if digits[0] in "01":
            return None
        return "+1" + digits

    if default_region == "GB":
        if digits.startswith("0"):
            digits = digits[1:]
        if not 9 <= len(digits) <= 10:
            return None
        return "+44" + digits

    return None
