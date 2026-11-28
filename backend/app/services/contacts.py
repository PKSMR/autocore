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

    # 3. First name / token / alias / relationship matches (plus honorific-insensitive)
    q_stripped = _HONORIFIC_PREFIX_RE.sub("", q).strip()
    matched: list[Contact] = []
    for c in contacts:
        tokens = c.normalized_name.split()
        aliases = [a.lower() for a in json.loads(c.aliases_json or "[]")]
        rel = (c.relationship_label or "").lower()
        name_no_hon = _HONORIFIC_PREFIX_RE.sub("", c.normalized_name).strip()
        if (
            q in tokens
            or q in aliases
            or (rel and q == rel)
            or c.normalized_name.startswith(q + " ")
            or (q_stripped and (q_stripped == name_no_hon or name_no_hon.startswith(q_stripped + " ") or q_stripped in name_no_hon.split() or q_stripped in aliases))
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
        for c in contacts:
            c_phon = _canonical_phonetic(c.name)
            c_tokens = c_phon.split()
            aliases = [_canonical_phonetic(a) for a in json.loads(c.aliases_json or "[]")]
            if q_phon == c_phon or c_phon.startswith(q_phon + " ") or all(qt in c_tokens or qt in aliases for qt in q_tokens):
                phon_matched.append(c)
        if len(phon_matched) == 1:
            return ContactResolutionResult(status="resolved", matches=phon_matched, selected=phon_matched[0])
        if len(phon_matched) > 1:
            return ContactResolutionResult(status="ambiguous", matches=phon_matched)

    return ContactResolutionResult(status="not_found", matches=[])


def to_contact_response(contact: Contact) -> ContactResponse:
    return ContactResponse(
        id=contact.id,
        name=contact.name,
        phone_e164=contact.phone_e164,
        email=contact.email,
        relationship_label=contact.relationship_label,
        aliases=json.loads(contact.aliases_json or "[]"),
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

    contact = Contact(
        name=name,
        normalized_name=name.lower(),
        phone_e164=phone_e164,
        email=email,
        relationship_label=rel,
        aliases_json=json.dumps(aliases),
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
    if req.aliases is not None:
        aliases = [sanitize_single_line_text(a, 64) for a in req.aliases if sanitize_single_line_text(a, 64)]
        contact.aliases_json = json.dumps(aliases)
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
