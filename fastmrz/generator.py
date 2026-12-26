"""Build MRZ lines from structured data (ICAO Doc 9303): the reverse of parsing."""
import re
import unicodedata
from datetime import date

from .parser import FORMATS, ICAO_FORMATS, check_digit

__all__ = ["generate_mrz"]

_ALNUM = re.compile(r"^[A-Z0-9<]*$")
_LETTERS = re.compile(r"^[A-Z<]*$")


# letters that are not an accented Latin letter, written as ICAO Doc 9303 part 3 recommends
_TRANSLITERATION = {"Æ": "AE", "Ø": "OE", "Œ": "OE", "Þ": "TH", "Ð": "D", "Đ": "D", "Ł": "L", "Ħ": "H",
                    "Ŋ": "N", "Ĳ": "IJ", "ẞ": "SS"}


def _ascii_upper(text):
    """Upper case with accents removed (É -> E, Ä -> A) and ICAO transliteration (Ø -> OE); ``None`` -> ``""``."""
    if text is None:
        return ""
    text = str(text).upper()    # also ß -> SS
    text = "".join(_TRANSLITERATION.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _name_part(text, what):
    """One name (surname or given names) as MRZ characters: separators become ``<``."""
    text = _ascii_upper(text).strip()
    text = text.replace("'", "").replace(".", "").replace(",", "")
    text = re.sub(r"[\s\-]+", "<", text)
    if not _LETTERS.match(text):
        raise ValueError("%s may only contain letters, spaces, hyphens and apostrophes: %r" % (what, text))
    return text


def _name_field(surname, given_name, width):
    """``SURNAME<<GIVEN<NAMES`` padded to ``width``, cut at the field length when too long.

    The detailed truncation rules of ICAO 9303 (shortening each name in turn) are not
    applied: a long name is simply cut, which keeps the surname whole whenever it fits.
    """
    surname = _name_part(surname, "surname")
    given = _name_part(given_name, "given_name")
    if not surname:
        raise ValueError("surname is required")
    field = surname + ("<<" + given if given else "")
    return field[:width].ljust(width, "<")


def _code(value, what, width, letters_only=True, required=True):
    value = _ascii_upper(value).strip().replace(" ", "<")
    if required and not value.strip("<"):
        raise ValueError("%s is required" % what)
    pattern = _LETTERS if letters_only else _ALNUM
    if not pattern.match(value):
        raise ValueError("%s has invalid characters: %r" % (what, value))
    if len(value) > width:
        raise ValueError("%s is longer than %d characters: %r" % (what, width, value))
    return value.ljust(width, "<")


def _date(value, what):
    """``YYYY-MM-DD`` (``00`` for an unknown month or day) or ``YYMMDD`` -> ``YYMMDD``; empty -> fillers."""
    value = str(value or "").strip()
    if not value:
        return "<" * 6
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", value) or re.match(r"^(\d{2})(\d{2})(\d{2})$", value)
    if not m:
        raise ValueError("%s must be YYYY-MM-DD or YYMMDD: %r" % (what, value))
    year, month, day = (int(g) for g in m.groups())
    if month > 12 or day > 31:
        raise ValueError("%s is not a valid date: %r" % (what, value))
    if month and day:
        try:
            date(year if year > 99 else 2000 + year, month, day)
        except ValueError:
            raise ValueError("%s is not a valid date: %r" % (what, value))
    return "%02d%02d%02d" % (year % 100, month, day)


def _sex(value):
    value = _ascii_upper(value or "").strip() or "<"
    if value not in ("M", "F", "X", "<"):
        raise ValueError("sex must be M, F, X or empty: %r" % value)
    return value


def generate_mrz(
    mrz_type: str,
    *,
    document_code: str,
    issuer_code: str,
    surname: str,
    given_name: str = "",
    document_number: str,
    nationality_code: str = "",
    birth_date: str = "",
    sex: str = "",
    expiry_date: str = "",
    optional_data: str = "",
    optional_data_1: str = "",
    optional_data_2: str = "",
) -> str:
    """Build the MRZ of a document from its fields.

    The arguments use the same names and formats as the result of
    :meth:`FastMRZ.get_details`, so ``get_details(generate_mrz(...), input_type="text")``
    gives the same fields back.

    Args:
        mrz_type: ``"TD1"``, ``"TD2"``, ``"TD3"``, ``"MRVA"`` or ``"MRVB"``.
        document_code: 1-2 letters, e.g. ``"P"``, ``"I"``, ``"ID"``, ``"V"``. Visas
            (MRVA, MRVB) start with ``V``; the other formats must not.
        issuer_code: Issuing state, up to 3 letters (``"D"`` is padded to ``"D<<"``).
        surname, given_name: Names. Letters are upper-cased and accents removed
            (``É`` -> ``E``, ``Ä`` -> ``A``), other letters transliterated as ICAO 9303
            recommends (``Ø`` -> ``OE``, ``Æ`` -> ``AE``, ``ß`` -> ``SS``); spaces and hyphens become ``<``;
            apostrophes, full stops and commas are dropped. A name field that is too
            long is cut at the field length.
        document_number: Letters and digits. Up to 9 characters, except TD1, where a
            longer number continues in the optional data of line 1 as ICAO 9303 describes.
        nationality_code: Up to 3 letters; empty for ``<<<``.
        birth_date, expiry_date: ``YYYY-MM-DD`` (as ``get_details`` returns them) or
            ``YYMMDD``. ``00`` marks an unknown month or day; empty for ``<<<<<<``.
        sex: ``"M"``, ``"F"``, ``"X"`` or empty for ``<``.
        optional_data: Optional data of TD2, TD3, MRVA and MRVB.
        optional_data_1, optional_data_2: Optional data of TD1 lines 1 and 2.

    ``None`` is treated like an empty string.

    Returns:
        The MRZ lines joined by ``"\\n"``, with every check digit computed.

    Raises:
        ValueError: An unknown ``mrz_type``, a missing or invalid field, or a field
            longer than the format allows.
    """
    mrz_type = str(mrz_type).upper()
    if mrz_type not in ICAO_FORMATS:
        raise ValueError("mrz_type must be one of %s: %r" % (", ".join(sorted(ICAO_FORMATS)), mrz_type))
    n_lines, width = FORMATS[mrz_type]

    doc = _code(document_code, "document_code", 2)
    if not doc[0].isalpha():
        raise ValueError("document_code must start with a letter: %r" % document_code)
    visa = mrz_type in ("MRVA", "MRVB")
    if visa != (doc[0] == "V"):
        raise ValueError("document_code of %s must %sstart with V: %r"
                         % (mrz_type, "" if visa else "not ", document_code))
    issuer = _code(issuer_code, "issuer_code", 3)
    nationality = _code(nationality_code, "nationality_code", 3, required=False)
    number = _ascii_upper(document_number).strip().replace(" ", "")
    if not number or not _ALNUM.match(number) or "<" in number:
        raise ValueError("document_number must be letters and digits: %r" % document_number)
    birth = _date(birth_date, "birth_date")
    expiry = _date(expiry_date, "expiry_date")
    sx = _sex(sex)

    if mrz_type == "TD1":
        if optional_data:
            raise ValueError("TD1 uses optional_data_1 and optional_data_2, not optional_data")
        opt1 = _code(optional_data_1, "optional_data_1", 15, letters_only=False, required=False).rstrip("<")
        if len(number) > 9:
            if opt1:
                raise ValueError("a TD1 document number longer than 9 characters fills the optional data "
                                 "of line 1: leave optional_data_1 empty")
            # first 9 characters in the number field, a filler as its check digit, then the
            # rest of the number and its check digit in the optional data
            opt1 = number[9:] + check_digit(number)
            number_field = number[:9] + "<"
        else:
            number_field = number.ljust(9, "<") + check_digit(number.ljust(9, "<"))
        if len(opt1) > 15:
            raise ValueError("document_number and optional_data_1 do not fit into TD1 line 1")
        opt2 = _code(optional_data_2, "optional_data_2", 11, letters_only=False, required=False)
        line1 = doc + issuer + number_field + opt1.ljust(15, "<")
        line2 = birth + check_digit(birth) + sx + expiry + check_digit(expiry) + nationality + opt2
        composite = line1[5:30] + line2[0:7] + line2[8:15] + line2[18:29]
        line2 += check_digit(composite)
        line3 = _name_field(surname, given_name, 30)
        lines = [line1, line2, line3]
    else:
        if optional_data_1 or optional_data_2:
            raise ValueError("%s uses optional_data, not optional_data_1 / optional_data_2" % mrz_type)
        if len(number) > 9:
            raise ValueError("document_number of %s is at most 9 characters: %r" % (mrz_type, number))
        # optional data length: what is left of line 2 after the fixed fields and check digits
        opt_len = {"TD3": 14, "TD2": 7, "MRVA": 16, "MRVB": 8}[mrz_type]
        opt = _code(optional_data, "optional_data", opt_len, letters_only=False, required=False)
        number_field = number.ljust(9, "<")
        line1 = doc + issuer + _name_field(surname, given_name, width - 5)
        line2 = (number_field + check_digit(number_field) + nationality + birth + check_digit(birth) + sx
                 + expiry + check_digit(expiry) + opt)
        if mrz_type == "TD3":
            line2 += check_digit(opt)
        if mrz_type in ("TD3", "TD2"):
            composite = line2[0:10] + line2[13:20] + line2[21:]
            line2 += check_digit(composite)
        lines = [line1, line2]

    assert len(lines) == n_lines and all(len(ln) == width for ln in lines), lines
    return "\n".join(lines)
