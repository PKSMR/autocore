from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationDomainError
from app.core.security import sanitize_single_line_text
from app.persistence.models import Contact
from app.schemas.api import ContactCreateRequest, ContactResponse, ContactUpdateRequest

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


def normalize_phone(raw_phone: str | None, default_region: str | None = None) -> str | None:
    """Normalize phone numbers to E.164 when international code or configured region allows."""
    if not raw_phone or not raw_phone.strip():
        return None
    cleaned = raw_phone.strip()
    try:
        import phonenumbers
        if cleaned.startswith("+"):
            parsed = phonenumbers.parse(cleaned, None)
        elif default_region:
            parsed = phonenumbers.parse(cleaned, default_region)
        else:
            digits = re.sub(r"[\s\-()]", "", cleaned)
            if len(digits) == 10 and digits[0] in {"6", "7", "8", "9"}:
                parsed = phonenumbers.parse(cleaned, "IN")
            else:
                raise ValidationDomainError(
                    "Phone number must include an international dialing code (for example, +91 or +1)."
                )
        if not phonenumbers.is_valid_number(parsed):
            raise ValidationDomainError("The provided phone number is not valid.")
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except ImportError:
        compact = re.sub(r"[\s\-()]", "", cleaned)
        if compact.startswith("+"):
            if not _E164_RE.match(compact):
                raise ValidationDomainError("Invalid phone number format. Use E.164 such as +919800000101.") from None
            return compact
        if len(compact) == 10 and compact.isdigit() and compact[0] in {"6", "7", "8", "9"}:
            return f"+91{compact}"
        raise ValidationDomainError(
            "Phone number must include an international dialing code (for example, +91 or +1)."
        ) from None
    except Exception as exc:
        if isinstance(exc, ValidationDomainError):
            raise
        raise ValidationDomainError("Invalid phone number format. Include country code such as +91.") from exc


@dataclass(slots=True)
class ContactResolutionResult:
    status: str  # resolved | ambiguous | not_found
    matches: list[Contact]
    selected: Contact | None = None


_HONORIFIC_PREFIX_RE = re.compile(r"^(?:dr|mr|mrs|ms|prof|श्री|डॉ)\.?\s+", re.IGNORECASE)

_DEVA_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
    "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}
_DEVA_INDEP_VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEVA_MATRAS = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
}
_DEVA_VIRAMA = "्"

# Curated Hindi / Hinglish / English alternate spellings for contact lookup (only for contact resolution, never body replacement).
_ALTERNATE_SPELLING_GROUPS: tuple[tuple[str, ...], ...] = (
    ("maa", "ma", "mummy", "mummi", "mom", "mata", "माँ", "मां", "मम्मी"),
    ("papa", "paapa", "dad", "daddy", "baba", "पिता", "पापा", "डैड"),
    ("bhai", "bhaiya", "bhaiyya", "brother", "bro", "भाई", "भैया"),
    ("behen", "bhen", "behna", "sister", "didi", "बहन", "दीदी"),
    ("beta", "son", "बेटा"),
    ("beti", "daughter", "बेटी"),
    ("dost", "friend", "mitr", "दोस्त", "मित्र"),
    ("doctor", "daktar", "doc", "dr", "डॉक्टर", "डाक्टर"),
)
_ALTERNATE_CANONICAL_MAP: dict[str, set[str]] = {}
for _group in _ALTERNATE_SPELLING_GROUPS:
    _norm_group = {g.lower() for g in _group}
    for _item in _norm_group:
        _ALTERNATE_CANONICAL_MAP[_item] = _norm_group


def parse_aliases_payload(raw_json: str | None) -> tuple[list[str], str | None]:
    """Decode aliases_json supporting both legacy JSON list and structured dict with pronunciation_hint."""
    if not raw_json:
        return [], None
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return [], None
    if isinstance(parsed, list):
        return [str(a) for a in parsed if isinstance(a, str) and a.strip()], None
    if isinstance(parsed, dict):
        raw_aliases = parsed.get("aliases") or []
        aliases = [str(a) for a in raw_aliases if isinstance(a, str) and a.strip()]
        hint_raw = parsed.get("pronunciation_hint")
        hint = str(hint_raw).strip() if isinstance(hint_raw, str) and hint_raw.strip() else None
        return aliases, hint
    return [], None


def serialize_aliases_payload(aliases: list[str], pronunciation_hint: str | None = None) -> str:
    """Encode aliases and optional pronunciation_hint safely into aliases_json."""
    clean_aliases: list[str] = []
    seen_lower: set[str] = set()
    for a in aliases:
        cleaned = sanitize_single_line_text(a, 64)
        if cleaned and cleaned.lower() not in seen_lower:
            seen_lower.add(cleaned.lower())
            clean_aliases.append(cleaned)
    clean_hint = sanitize_single_line_text(pronunciation_hint, 120) if pronunciation_hint else None
    if clean_hint:
        return json.dumps({"aliases": clean_aliases, "pronunciation_hint": clean_hint})
    return json.dumps(clean_aliases)


def get_contact_aliases(contact: Contact) -> list[str]:
    aliases, _ = parse_aliases_payload(contact.aliases_json)
    return aliases


def get_contact_pronunciation_hint(contact: Contact) -> str | None:
    _, hint = parse_aliases_payload(contact.aliases_json)
    return hint


def _transliterate_devanagari(text: str) -> str:
    """Lightweight deterministic Devanagari-to-Latin phonetic transliteration."""
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        # Nukta composite check
        if i + 1 < n and text[i + 1] == "़" and (ch + "़") in _DEVA_CONSONANTS:
            ch = ch + "़"
            i += 1
        if ch in _DEVA_CONSONANTS:
            out.append(_DEVA_CONSONANTS[ch])
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == _DEVA_VIRAMA:
                i += 2
                continue
            if nxt in _DEVA_MATRAS:
                out.append(_DEVA_MATRAS[nxt])
                i += 2
                continue
            # Inherent 'a' if next is another Devanagari letter (not word end / punctuation)
            if nxt and (nxt in _DEVA_CONSONANTS or nxt in {"ं", "ँ", "ः"}):
                out.append("a")
        elif ch in _DEVA_INDEP_VOWELS:
            out.append(_DEVA_INDEP_VOWELS[ch])
        elif ch in _DEVA_MATRAS:
            out.append(_DEVA_MATRAS[ch])
        elif ch in {"ं", "ँ"}:
            out.append("n")
        elif ch == "्":
            pass
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _canonical_phonetic(text: str) -> str:
    t = _HONORIFIC_PREFIX_RE.sub("", text.strip())
    if re.search(r"[\u0900-\u097F]", t):
        t = _transliterate_devanagari(t)
    t = t.lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"ee|ii|ea", "i", t)
    t = re.sub(r"oo|uu", "u", t)
    t = re.sub(r"aa", "a", t)
    t = re.sub(r"ph", "f", t)
    t = t.replace("w", "v")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def resolve_contact_by_query(db: Session, query: str) -> ContactResolutionResult:
    """Resolve a contact deterministically by ID, full name, token, alias, honorific, or Devanagari phonetic form."""
    q = query.strip().lower()
    if not q:
        return ContactResolutionResult(status="not_found", matches=[])

    contacts = list(db.scalars(select(Contact).order_by(Contact.name)).all())
    if not contacts:
        return ContactResolutionResult(status="not_found", matches=[])

    # 1. Exact ID match
    for c in contacts:
        if c.id.lower() == q:
            return ContactResolutionResult(status="resolved", matches=[c], selected=c)

    # 2. Exact full name match
    exact_full = [c for c in contacts if c.normalized_name == q]
    if len(exact_full) == 1:
        return ContactResolutionResult(status="resolved", matches=exact_full, selected=exact_full[0])
    if len(exact_full) > 1:
        return ContactResolutionResult(status="ambiguous", matches=exact_full)

    # 3. First name / token / alias / relationship / pronunciation hint matches (plus honorific-insensitive)
    q_stripped = _HONORIFIC_PREFIX_RE.sub("", q).strip()
    q_alt_forms = _ALTERNATE_CANONICAL_MAP.get(q_stripped or q, set())
    matched: list[Contact] = []
    for c in contacts:
        raw_aliases, hint = parse_aliases_payload(c.aliases_json)
        tokens = c.normalized_name.split()
        aliases = [a.lower() for a in raw_aliases]
        if hint:
            aliases.append(hint.lower())
        rel = (c.relationship_label or "").lower()
        name_no_hon = _HONORIFIC_PREFIX_RE.sub("", c.normalized_name).strip()
        contact_terms = set(tokens) | set(aliases) | ({rel} if rel else set())
        if (
            q in tokens
            or q in aliases
            or (rel and q == rel)
            or c.normalized_name.startswith(q + " ")
            or (q_stripped and (q_stripped == name_no_hon or name_no_hon.startswith(q_stripped + " ") or q_stripped in name_no_hon.split() or q_stripped in aliases))
            or (q_alt_forms and bool(q_alt_forms & contact_terms))
        ):
            matched.append(c)

    if len(matched) == 1:
        return ContactResolutionResult(status="resolved", matches=matched, selected=matched[0])
    if len(matched) > 1:
        return ContactResolutionResult(status="ambiguous", matches=matched)

    # 4. Devanagari transliteration / phonetic token matching
    q_phon = _canonical_phonetic(query)
    if q_phon:
        phon_matched: list[Contact] = []
        q_tokens = q_phon.split()
        q_phon_alts = _ALTERNATE_CANONICAL_MAP.get(q_phon, set())
        for c in contacts:
            raw_aliases, hint = parse_aliases_payload(c.aliases_json)
            c_phon = _canonical_phonetic(c.name)
            c_tokens = c_phon.split()
            aliases = [_canonical_phonetic(a) for a in raw_aliases]
            if hint:
                aliases.append(_canonical_phonetic(hint))
            rel_phon = _canonical_phonetic(c.relationship_label) if c.relationship_label else ""
            if (
                q_phon == c_phon
                or c_phon.startswith(q_phon + " ")
                or all(qt in c_tokens or qt in aliases or (rel_phon and qt == rel_phon) for qt in q_tokens)
                or (q_phon_alts and any(_canonical_phonetic(alt) in (set(c_tokens) | set(aliases) | ({rel_phon} if rel_phon else set())) for alt in q_phon_alts))
            ):
                phon_matched.append(c)
        if len(phon_matched) == 1:
            return ContactResolutionResult(status="resolved", matches=phon_matched, selected=phon_matched[0])
        if len(phon_matched) > 1:
            return ContactResolutionResult(status="ambiguous", matches=phon_matched)

    return ContactResolutionResult(status="not_found", matches=[])


def to_contact_response(contact: Contact) -> ContactResponse:
    aliases, hint = parse_aliases_payload(contact.aliases_json)
    return ContactResponse(
        id=contact.id,
        name=contact.name,
        phone_e164=contact.phone_e164,
        email=contact.email,
        relationship_label=contact.relationship_label,
        aliases=aliases,
        pronunciation_hint=hint,
        is_demo=contact.is_demo,
        created_at=contact.created_at,
        updated_at=contact.updated_at,
    )


def create_contact(db: Session, req: ContactCreateRequest) -> Contact:
    name = sanitize_single_line_text(req.name, 120)
    if not name:
        raise ValidationDomainError("Contact name cannot be empty.")
    phone_e164 = normalize_phone(req.phone) if req.phone else None
    email = sanitize_single_line_text(str(req.email), 254).lower() if req.email else None
    rel = sanitize_single_line_text(req.relationship_label, 64) if req.relationship_label else None
    aliases = [sanitize_single_line_text(a, 64) for a in req.aliases if sanitize_single_line_text(a, 64)]
    if aliases and not getattr(req, "allow_duplicate_aliases", False):
        conflicts = find_duplicate_aliases(db, aliases)
        if conflicts:
            raise ValidationDomainError(
                f"Alias '{conflicts[0]['alias']}' is already used by another contact ({conflicts[0]['conflicting_contact_name']}).",
                details={"conflicts": conflicts},
            )

    contact = Contact(
        name=name,
        normalized_name=name.lower(),
        phone_e164=phone_e164,
        email=email,
        relationship_label=rel,
        aliases_json=serialize_aliases_payload(aliases, getattr(req, "pronunciation_hint", None)),
        is_demo=req.is_demo,
    )
    db.add(contact)
    db.flush()
    return contact


def update_contact(db: Session, contact_id: str, req: ContactUpdateRequest) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    if req.name is not None:
        clean_name = sanitize_single_line_text(req.name, 120)
        if not clean_name:
            raise ValidationDomainError("Contact name cannot be empty.")
        contact.name = clean_name
        contact.normalized_name = clean_name.lower()
    if req.phone is not None:
        contact.phone_e164 = normalize_phone(req.phone) if req.phone else None
    if req.email is not None:
        contact.email = sanitize_single_line_text(str(req.email), 254).lower() if req.email else None
    if req.relationship_label is not None:
        contact.relationship_label = sanitize_single_line_text(req.relationship_label, 64) or None

    existing_aliases, existing_hint = parse_aliases_payload(contact.aliases_json)
    next_aliases = existing_aliases
    if req.aliases is not None:
        next_aliases = [sanitize_single_line_text(a, 64) for a in req.aliases if sanitize_single_line_text(a, 64)]
        if next_aliases and not getattr(req, "allow_duplicate_aliases", False):
            conflicts = find_duplicate_aliases(db, next_aliases, exclude_contact_id=contact.id)
            if conflicts:
                raise ValidationDomainError(
                    f"Alias '{conflicts[0]['alias']}' is already used by another contact ({conflicts[0]['conflicting_contact_name']}).",
                    details={"conflicts": conflicts},
                )
    hint_set = "pronunciation_hint" in getattr(req, "model_fields_set", set())
    next_hint = req.pronunciation_hint if hint_set else existing_hint
    if req.aliases is not None or hint_set:
        contact.aliases_json = serialize_aliases_payload(next_aliases, next_hint)
    db.flush()
    return contact


def find_duplicate_aliases(
    db: Session,
    aliases: list[str],
    exclude_contact_id: str | None = None,
) -> list[dict[str, str]]:
    """Detect aliases that already belong to another contact (exact normalized or phonetic match)."""
    cleaned = [sanitize_single_line_text(a, 64) for a in aliases if sanitize_single_line_text(a, 64)]
    if not cleaned:
        return []

    others = list(db.scalars(select(Contact).order_by(Contact.name)).all())
    conflicts: list[dict[str, str]] = []
    for candidate in cleaned:
        cand_lower = candidate.lower()
        cand_phon = _canonical_phonetic(candidate)
        for other in others:
            if exclude_contact_id and other.id == exclude_contact_id:
                continue
            other_aliases, _ = parse_aliases_payload(other.aliases_json)
            other_lower = {a.lower() for a in other_aliases}
            other_phons = {_canonical_phonetic(a) for a in other_aliases if _canonical_phonetic(a)}
            if cand_lower in other_lower or (cand_phon and cand_phon in other_phons):
                conflicts.append(
                    {
                        "alias": candidate,
                        "conflicting_contact_id": other.id,
                        "conflicting_contact_name": other.name,
                    }
                )
    return conflicts


def add_contact_alias(
    db: Session,
    contact_id: str,
    alias: str,
    *,
    allow_duplicate: bool = False,
) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    clean_alias = sanitize_single_line_text(alias, 64)
    if not clean_alias:
        raise ValidationDomainError("Alias cannot be empty.")

    if not allow_duplicate:
        conflicts = find_duplicate_aliases(db, [clean_alias], exclude_contact_id=contact_id)
        if conflicts:
            raise ValidationDomainError(
                f"Alias '{clean_alias}' is already used by another contact ({conflicts[0]['conflicting_contact_name']}).",
                details={"conflicts": conflicts},
            )

    aliases, hint = parse_aliases_payload(contact.aliases_json)
    if clean_alias.lower() not in {a.lower() for a in aliases}:
        aliases.append(clean_alias)
        contact.aliases_json = serialize_aliases_payload(aliases, hint)
        db.flush()
    return contact


def update_contact_alias(
    db: Session,
    contact_id: str,
    old_alias: str,
    new_alias: str,
    *,
    allow_duplicate: bool = False,
) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    clean_old = sanitize_single_line_text(old_alias, 64)
    clean_new = sanitize_single_line_text(new_alias, 64)
    if not clean_old or not clean_new:
        raise ValidationDomainError("Both old_alias and new_alias must be non-empty.")

    aliases, hint = parse_aliases_payload(contact.aliases_json)
    idx = next((i for i, a in enumerate(aliases) if a.lower() == clean_old.lower()), None)
    if idx is None:
        raise NotFoundError("ContactAlias", clean_old)

    if not allow_duplicate:
        conflicts = find_duplicate_aliases(db, [clean_new], exclude_contact_id=contact_id)
        if conflicts:
            raise ValidationDomainError(
                f"Alias '{clean_new}' is already used by another contact ({conflicts[0]['conflicting_contact_name']}).",
                details={"conflicts": conflicts},
            )

    aliases[idx] = clean_new
    contact.aliases_json = serialize_aliases_payload(aliases, hint)
    db.flush()
    return contact


def delete_contact_alias(db: Session, contact_id: str, alias: str) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    clean_alias = sanitize_single_line_text(alias, 64)
    aliases, hint = parse_aliases_payload(contact.aliases_json)
    remaining = [a for a in aliases if a.lower() != clean_alias.lower()]
    if len(remaining) == len(aliases):
        raise NotFoundError("ContactAlias", clean_alias)
    contact.aliases_json = serialize_aliases_payload(remaining, hint)
    db.flush()
    return contact


def set_contact_pronunciation_hint(
    db: Session,
    contact_id: str,
    pronunciation_hint: str | None,
) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    aliases, _ = parse_aliases_payload(contact.aliases_json)
    contact.aliases_json = serialize_aliases_payload(aliases, pronunciation_hint)
    db.flush()
    return contact


def delete_contact(db: Session, contact_id: str) -> None:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise NotFoundError("Contact", contact_id)
    db.delete(contact)
    db.flush()


def seed_fictional_demo_contacts(db: Session) -> list[Contact]:
    """Seed explicitly fictional demonstration contacts only if directory is empty."""
    existing = db.scalars(select(Contact).limit(1)).first()
    if existing is not None:
        return []

    samples = [
        ContactCreateRequest(
            name="Aman Verma (Demo)",
            phone="+919800000101",
            email="aman.verma.demo@example.com",
            relationship_label="son",
            aliases=["beta", "son", "aman"],
            is_demo=True,
        ),
        ContactCreateRequest(
            name="Rahul Sharma (Demo)",
            phone="+919800000102",
            email="rahul.sharma.demo@example.com",
            relationship_label="friend",
            aliases=["rahul"],
            is_demo=True,
        ),
        ContactCreateRequest(
            name="Dr. Meera Nair (Demo)",
            phone="+919800000103",
            email="meera.nair.demo@example.com",
            relationship_label="doctor",
            aliases=["doctor", "dr meera"],
            is_demo=True,
        ),
    ]
    created = [create_contact(db, s) for s in samples]
    return created
