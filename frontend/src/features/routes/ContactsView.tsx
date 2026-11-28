import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Pencil, Plus, Search, Trash2, UserPlus, Users, X } from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import {
  Alert,
  Button,
  Card,
  Dialog,
  EmptyState,
  LoadingState,
  StatusLabel,
  TextField,
} from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import { pluralize } from "../../i18n";
import type { Contact, ContactCreateRequest, ContactUpdateRequest } from "../../types/autocore";
import { pickLocale } from "./UndoConfirmDialog";
import routeStyles from "./RoutePage.module.css";
import styles from "./ContactsView.module.css";

interface ContactFormValues {
  name: string;
  phone: string;
  email: string;
  relationship_label: string;
  aliases: string;
  pronunciation_hint: string;
  allow_duplicate_aliases: boolean;
}

interface ContactFormErrors {
  name?: string;
  phone?: string;
  email?: string;
  relationship_label?: string;
  aliases?: string;
  pronunciation_hint?: string;
}

interface AliasConflictItem {
  alias: string;
  conflicting_contact_id?: string;
  conflicting_contact_name: string;
}

interface ContactErrorState {
  message: string;
  hint: string | null;
  conflicts: AliasConflictItem[];
}

interface NoticeBanner {
  variant: "info" | "success" | "warning" | "error";
  title: string;
  message: string;
}

const EMPTY_FORM: ContactFormValues = {
  name: "",
  phone: "",
  email: "",
  relationship_label: "",
  aliases: "",
  pronunciation_hint: "",
  allow_duplicate_aliases: false,
};

const E164_PHONE_RE = /^\+[1-9]\d{6,14}$/;
const INDIAN_MOBILE_RE = /^[6-9]\d{9}$/;
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

function extractConflicts(err: ApiError): AliasConflictItem[] {
  const raw = err.details?.conflicts;
  if (!Array.isArray(raw)) return [];
  const items: AliasConflictItem[] = [];
  for (const entry of raw) {
    if (
      typeof entry === "object" &&
      entry !== null &&
      typeof (entry as Record<string, unknown>).alias === "string" &&
      typeof (entry as Record<string, unknown>).conflicting_contact_name === "string"
    ) {
      items.push({
        alias: (entry as Record<string, unknown>).alias as string,
        conflicting_contact_name: (entry as Record<string, unknown>)
          .conflicting_contact_name as string,
        conflicting_contact_id:
          typeof (entry as Record<string, unknown>).conflicting_contact_id === "string"
            ? ((entry as Record<string, unknown>).conflicting_contact_id as string)
            : undefined,
      });
    }
  }
  return items;
}

function formatApiError(err: unknown, fallbackMessage: string): ContactErrorState {
  if (err instanceof ApiError) {
    return {
      message: err.message || fallbackMessage,
      hint: err.recoveryHint,
      conflicts: extractConflicts(err),
    };
  }
  if (err instanceof Error && err.message) {
    return { message: err.message, hint: null, conflicts: [] };
  }
  return { message: fallbackMessage, hint: null, conflicts: [] };
}

function sortContactsByName(items: Contact[]): Contact[] {
  return [...items].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
}

export function ContactsView({ onBackHome }: { onBackHome: () => void }) {
  const { uiLanguage, t } = useAccessibility();

  const [contacts, setContacts] = useState<Contact[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ContactErrorState | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [notice, setNotice] = useState<NoticeBanner | null>(null);
  const [isSeedingDemo, setIsSeedingDemo] = useState(false);

  const [formOpen, setFormOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<Contact | null>(null);
  const [formValues, setFormValues] = useState<ContactFormValues>(EMPTY_FORM);
  const [formErrors, setFormErrors] = useState<ContactFormErrors>({});
  const [submitError, setSubmitError] = useState<ContactErrorState | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const [deletingContact, setDeletingContact] = useState<Contact | null>(null);
  const [deleteError, setDeleteError] = useState<ContactErrorState | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const searchInputRef = useRef<HTMLInputElement>(null);

  const validateContactForm = useCallback(
    (values: ContactFormValues): { errors: ContactFormErrors; parsedAliases: string[] } => {
      const errors: ContactFormErrors = {};

      const trimmedName = values.name.trim();
      if (!trimmedName) {
        errors.name = t("contacts.validationNameRequired");
      } else if (trimmedName.length > 120) {
        errors.name = pickLocale(
          uiLanguage,
          "Contact name must be 120 characters or fewer.",
          "संपर्क का नाम 120 अक्षरों या उससे कम होना चाहिए।",
        );
      }

      const trimmedPhone = values.phone.trim();
      if (trimmedPhone) {
        if (trimmedPhone.length > 32) {
          errors.phone = pickLocale(
            uiLanguage,
            "Phone number must be 32 characters or fewer.",
            "फ़ोन नंबर 32 अक्षरों या उससे कम होना चाहिए।",
          );
        } else {
          const compactPhone = trimmedPhone.replace(/[\s\-()]/g, "");
          const validInternational =
            compactPhone.startsWith("+") && E164_PHONE_RE.test(compactPhone);
          const validIndianMobile =
            !compactPhone.startsWith("+") && INDIAN_MOBILE_RE.test(compactPhone);
          if (!validInternational && !validIndianMobile) {
            errors.phone = pickLocale(
              uiLanguage,
              "Enter an international number like +919800000101 or a 10-digit Indian mobile number starting with 6–9.",
              "+919800000101 जैसा अंतरराष्ट्रीय नंबर या 6–9 से शुरू होने वाला 10 अंकों का भारतीय मोबाइल नंबर दर्ज करें।",
            );
          }
        }
      }

      const trimmedEmail = values.email.trim();
      if (trimmedEmail) {
        if (trimmedEmail.length > 254 || /[\r\n\0]/.test(trimmedEmail)) {
          errors.email = pickLocale(
            uiLanguage,
            "Email address must be 254 characters or fewer.",
            "ईमेल पता 254 अक्षरों या उससे कम होना चाहिए।",
          );
        } else if (!EMAIL_RE.test(trimmedEmail)) {
          errors.email = pickLocale(
            uiLanguage,
            "Enter a valid email address (for example, name@example.com).",
            "मान्य ईमेल पता दर्ज करें (उदाहरण के लिए, name@example.com)।",
          );
        }
      }

      const trimmedRelationship = values.relationship_label.trim();
      if (trimmedRelationship.length > 64) {
        errors.relationship_label = pickLocale(
          uiLanguage,
          "Relationship label must be 64 characters or fewer.",
          "संबंध लेबल 64 अक्षरों या उससे कम होना चाहिए।",
        );
      }

      const parsedAliases = values.aliases
        .split(",")
        .map((alias) => alias.trim())
        .filter(Boolean);

      if (parsedAliases.length > 10) {
        errors.aliases = pickLocale(
          uiLanguage,
          "Enter at most 10 comma-separated aliases.",
          "कॉमा से अलग अधिकतम 10 उपनाम दर्ज करें।",
        );
      } else if (parsedAliases.some((alias) => alias.length > 64)) {
        errors.aliases = pickLocale(
          uiLanguage,
          "Each alias must be 64 characters or fewer.",
          "प्रत्येक उपनाम 64 अक्षरों या उससे कम होना चाहिए।",
        );
      }

      const trimmedHint = values.pronunciation_hint.trim();
      if (trimmedHint.length > 120) {
        errors.pronunciation_hint = pickLocale(
          uiLanguage,
          "Pronunciation hint must be 120 characters or fewer.",
          "उच्चारण संकेत 120 अक्षरों या उससे कम होना चाहिए।",
        );
      }

      return { errors, parsedAliases };
    },
    [t, uiLanguage],
  );

  useEffect(() => {
    const controller = new AbortController();
    setIsLoading(true);
    setLoadError(null);

    autoCoreApi
      .listContacts(searchQuery, controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return;
        setContacts(items);
        setIsLoading(false);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.isAborted) return;
        setLoadError(
          formatApiError(
            err,
            pickLocale(uiLanguage, "Unable to load saved contacts.", "सहेजे गए संपर्क लोड नहीं हो सके।"),
          ),
        );
        setIsLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [searchQuery, reloadToken, uiLanguage]);

  const handleRetryLoad = useCallback(() => {
    setReloadToken((prev) => prev + 1);
  }, []);

  const handleClearSearch = useCallback(() => {
    setSearchQuery("");
    searchInputRef.current?.focus();
  }, []);

  const openCreateDialog = useCallback(() => {
    setEditingContact(null);
    setFormValues(EMPTY_FORM);
    setFormErrors({});
    setSubmitError(null);
    setFormOpen(true);
  }, []);

  const openEditDialog = useCallback((contact: Contact) => {
    setEditingContact(contact);
    setFormValues({
      name: contact.name,
      phone: contact.phone_e164 ?? "",
      email: contact.email ?? "",
      relationship_label: contact.relationship_label ?? "",
      aliases: contact.aliases.join(", "),
      pronunciation_hint: contact.pronunciation_hint ?? "",
      allow_duplicate_aliases: false,
    });
    setFormErrors({});
    setSubmitError(null);
    setFormOpen(true);
  }, []);

  const closeFormDialog = useCallback(() => {
    if (isSaving) return;
    setFormOpen(false);
    setEditingContact(null);
    setFormErrors({});
    setSubmitError(null);
  }, [isSaving]);

  const handleFormSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSaving) return;

    const { errors, parsedAliases } = validateContactForm(formValues);
    if (Object.keys(errors).length > 0) {
      setFormErrors(errors);
      return;
    }

    setFormErrors({});
    setSubmitError(null);
    setIsSaving(true);

    const trimmedName = formValues.name.trim();
    const trimmedPhone = formValues.phone.trim() || null;
    const trimmedEmail = formValues.email.trim() || null;
    const trimmedRelationship = formValues.relationship_label.trim() || null;
    const trimmedHint = formValues.pronunciation_hint.trim();

    try {
      if (editingContact) {
        const payload: ContactUpdateRequest = {
          name: trimmedName,
          phone: trimmedPhone,
          email: trimmedEmail,
          relationship_label: trimmedRelationship,
          aliases: parsedAliases,
          ...(trimmedHint || editingContact.pronunciation_hint
            ? { pronunciation_hint: trimmedHint || null }
            : {}),
          ...(formValues.allow_duplicate_aliases ? { allow_duplicate_aliases: true } : {}),
        };
        const updated = await autoCoreApi.updateContact(editingContact.id, payload);
        setContacts((prev) =>
          sortContactsByName(prev.map((item) => (item.id === updated.id ? updated : item))),
        );
        setNotice({
          variant: "success",
          title: pickLocale(uiLanguage, "Contact updated", "संपर्क अपडेट हुआ"),
          message: pickLocale(
            uiLanguage,
            `Saved changes to ${updated.name}.`,
            `${updated.name} के बदलाव सहेजे गए।`,
          ),
        });
      } else {
        const payload: ContactCreateRequest = {
          name: trimmedName,
          phone: trimmedPhone,
          email: trimmedEmail,
          relationship_label: trimmedRelationship,
          aliases: parsedAliases,
          ...(trimmedHint ? { pronunciation_hint: trimmedHint } : {}),
          ...(formValues.allow_duplicate_aliases ? { allow_duplicate_aliases: true } : {}),
        };
        const created = await autoCoreApi.createContact(payload);
        if (searchQuery.trim() === "") {
          setContacts((prev) => sortContactsByName([...prev, created]));
        } else {
          setSearchQuery("");
        }
        setNotice({
          variant: "success",
          title: pickLocale(uiLanguage, "Contact added", "संपर्क जोड़ा गया"),
          message: pickLocale(
            uiLanguage,
            `${created.name} is now available for WhatsApp and email drafts.`,
            `${created.name} अब WhatsApp और ईमेल ड्राफ्ट के लिए उपलब्ध हैं।`,
          ),
        });
      }

      setFormOpen(false);
      setEditingContact(null);
      setFormValues(EMPTY_FORM);
    } catch (err) {
      setSubmitError(
        formatApiError(
          err,
          editingContact
            ? pickLocale(uiLanguage, "Unable to save contact changes.", "संपर्क बदलाव सहेजे नहीं जा सके।")
            : pickLocale(uiLanguage, "Unable to add contact.", "संपर्क जोड़ा नहीं जा सका।"),
        ),
      );
    } finally {
      setIsSaving(false);
    }
  };

  const openDeleteDialog = useCallback((contact: Contact) => {
    setDeletingContact(contact);
    setDeleteError(null);
  }, []);

  const closeDeleteDialog = useCallback(() => {
    if (isDeleting) return;
    setDeletingContact(null);
    setDeleteError(null);
  }, [isDeleting]);

  const handleConfirmDelete = async () => {
    if (isDeleting || !deletingContact) return;
    const target = deletingContact;
    setIsDeleting(true);
    setDeleteError(null);

    try {
      await autoCoreApi.deleteContact(target.id);
      setContacts((prev) => prev.filter((item) => item.id !== target.id));
      setDeletingContact(null);
      setNotice({
        variant: "info",
        title: pickLocale(uiLanguage, "Contact deleted", "संपर्क हटाया गया"),
        message: pickLocale(
          uiLanguage,
          `Removed ${target.name} from your contacts.`,
          `${target.name} को आपके संपर्कों से हटाया गया।`,
        ),
      });
    } catch (err) {
      setDeleteError(
        formatApiError(
          err,
          pickLocale(uiLanguage, `Unable to delete ${target.name}.`, `${target.name} को हटाया नहीं जा सका।`),
        ),
      );
    } finally {
      setIsDeleting(false);
    }
  };

  const handleSeedDemoContacts = async () => {
    if (isSeedingDemo) return;
    setIsSeedingDemo(true);
    setNotice(null);

    try {
      const seeded = await autoCoreApi.seedDemoContacts();
      if (seeded.length === 0) {
        setNotice({
          variant: "info",
          title: pickLocale(uiLanguage, "Demo contacts not added", "डेमो संपर्क नहीं जोड़े गए"),
          message: pickLocale(
            uiLanguage,
            "Demo contacts are only seeded when the contact list is empty. Remove existing contacts first if you want to seed the fictional demo set.",
            "डेमो संपर्क केवल तभी जोड़े जाते हैं जब संपर्क सूची खाली हो। काल्पनिक डेमो सेट जोड़ने के लिए पहले मौजूदा संपर्क हटाएं।",
          ),
        });
      } else {
        if (searchQuery.trim() !== "") {
          setSearchQuery("");
        }
        setContacts(sortContactsByName(seeded));
        setNotice({
          variant: "success",
          title: pickLocale(
            uiLanguage,
            "Fictional demo contacts added",
            "काल्पनिक डेमो संपर्क जोड़े गए",
          ),
          message: pluralize(uiLanguage, seeded.length, {
            one:
              uiLanguage === "hi"
                ? "परीक्षण के लिए {count} काल्पनिक डेमो संपर्क जोड़ा गया।"
                : "Added {count} fictional demo contact for testing.",
            other:
              uiLanguage === "hi"
                ? "परीक्षण के लिए {count} काल्पनिक डेमो संपर्क जोड़े गए।"
                : "Added {count} fictional demo contacts for testing.",
          }),
        });
      }
    } catch (err) {
      const formatted = formatApiError(
        err,
        pickLocale(uiLanguage, "Unable to add demo contacts.", "डेमो संपर्क जोड़े नहीं जा सके।"),
      );
      setNotice({
        variant: "error",
        title: pickLocale(uiLanguage, "Could not add demo contacts", "डेमो संपर्क नहीं जोड़े जा सके"),
        message: formatted.hint ? `${formatted.message} ${formatted.hint}` : formatted.message,
      });
    } finally {
      setIsSeedingDemo(false);
    }
  };

  const trimmedSearch = searchQuery.trim();
  const hasSearchFilter = trimmedSearch.length > 0;

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.header}>
        <div className={styles.topRow}>
          <div>
            <h1 className={`display-section ${routeStyles.title}`}>{t("contacts.title")}</h1>
            <p className={routeStyles.subtitle}>{t("contacts.subtitle")}</p>
          </div>
          <div className={styles.headerActions}>
            <Button variant="secondary" onClick={onBackHome}>
              {t("common.backHome")}
            </Button>
            <Button variant="primary" leadingIcon={<Plus size={18} />} onClick={openCreateDialog}>
              {t("contacts.addButton")}
            </Button>
          </div>
        </div>
      </header>

      {notice && (
        <Alert
          variant={notice.variant}
          title={notice.title}
          actions={
            <Button variant="secondary" onClick={() => setNotice(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {notice.message}
        </Alert>
      )}

      <section aria-label={pickLocale(uiLanguage, "Search saved contacts", "सहेजे गए संपर्क खोजें")}>
        <div className={styles.toolbar}>
          <div className={styles.searchFieldWrap}>
            <TextField
              ref={searchInputRef}
              label={t("contacts.searchLabel")}
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder={t("contacts.searchPlaceholder")}
            />
          </div>
          {searchQuery.length > 0 && (
            <div className={styles.searchActions}>
              <Button variant="secondary" leadingIcon={<X size={18} />} onClick={handleClearSearch}>
                {pickLocale(uiLanguage, "Clear search", "खोज साफ़ करें")}
              </Button>
            </div>
          )}
        </div>
      </section>

      {!isLoading && !loadError && (
        <div className={styles.summaryRow}>
          <p className={styles.resultCount} aria-live="polite">
            {hasSearchFilter
              ? pluralize(
                  uiLanguage,
                  contacts.length,
                  {
                    one:
                      uiLanguage === "hi"
                        ? '"{query}" के लिए {count} मेल खाता संपर्क'
                        : '{count} matching contact for "{query}"',
                    other:
                      uiLanguage === "hi"
                        ? '"{query}" के लिए {count} मेल खाते संपर्क'
                        : '{count} matching contacts for "{query}"',
                  },
                  { query: trimmedSearch },
                )
              : pluralize(uiLanguage, contacts.length, {
                  one: uiLanguage === "hi" ? "{count} सहेजा गया संपर्क" : "{count} saved contact",
                  other: uiLanguage === "hi" ? "{count} सहेजे गए संपर्क" : "{count} saved contacts",
                })}
          </p>
        </div>
      )}

      {isLoading ? (
        <LoadingState label={pickLocale(uiLanguage, "Loading contacts…", "संपर्क लोड हो रहे हैं…")} />
      ) : loadError ? (
        <Alert
          variant="error"
          title={pickLocale(uiLanguage, "Could not load contacts", "संपर्क लोड नहीं हो सके")}
          actions={
            <Button variant="secondary" onClick={handleRetryLoad}>
              {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
            </Button>
          }
        >
          <p>{loadError.message}</p>
          {loadError.hint && <p>{loadError.hint}</p>}
        </Alert>
      ) : contacts.length === 0 ? (
        hasSearchFilter ? (
          <EmptyState
            icon={<Search size={22} />}
            title={pickLocale(uiLanguage, "No matching contacts", "कोई मेल खाता संपर्क नहीं")}
            description={pickLocale(
              uiLanguage,
              `No saved contacts matched "${trimmedSearch}". Try a different name, alias, or clear the search filter.`,
              `"${trimmedSearch}" से कोई सहेजा गया संपर्क मेल नहीं खाया। दूसरा नाम, उपनाम आज़माएं या खोज साफ़ करें।`,
            )}
          />
        ) : (
          <EmptyState
            icon={<Users size={22} />}
            title={pickLocale(uiLanguage, "No saved contacts yet", "अभी कोई सहेजा गया संपर्क नहीं")}
            description={t("contacts.empty")}
            actions={
              <Button
                variant="secondary"
                leadingIcon={<UserPlus size={18} />}
                loading={isSeedingDemo}
                onClick={handleSeedDemoContacts}
              >
                {t("contacts.seedDemoButton")}
              </Button>
            }
          />
        )
      ) : (
        <ul className={styles.contactList} aria-label={t("contacts.title")}>
          {contacts.map((contact) => {
            const hasDetails = Boolean(
              contact.phone_e164 ||
                contact.email ||
                contact.aliases.length > 0 ||
                contact.pronunciation_hint,
            );
            return (
              <li key={contact.id}>
                <Card className={styles.contactCard}>
                  <div className={styles.cardHeader}>
                    <div className={styles.identity}>
                      <h2 className={styles.contactName}>{contact.name}</h2>
                      {(contact.is_demo || contact.relationship_label) && (
                        <div className={styles.badges}>
                          {contact.is_demo && (
                            <StatusLabel variant="accent">
                              {pickLocale(uiLanguage, "Demo contact", "डेमो संपर्क")}
                            </StatusLabel>
                          )}
                          {contact.relationship_label && (
                            <StatusLabel variant="neutral">{contact.relationship_label}</StatusLabel>
                          )}
                        </div>
                      )}
                    </div>
                    <div className={styles.cardActions}>
                      <Button
                        variant="secondary"
                        leadingIcon={<Pencil size={16} />}
                        aria-label={`${t("common.edit")} ${contact.name}`}
                        onClick={() => openEditDialog(contact)}
                      >
                        {t("common.edit")}
                      </Button>
                      <Button
                        variant="destructive"
                        leadingIcon={<Trash2 size={16} />}
                        aria-label={`${t("common.delete")} ${contact.name}`}
                        onClick={() => openDeleteDialog(contact)}
                      >
                        {t("common.delete")}
                      </Button>
                    </div>
                  </div>

                  {hasDetails ? (
                    <dl className={styles.detailsList}>
                      {contact.phone_e164 && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>
                            {pickLocale(uiLanguage, "Phone", "फ़ोन")}
                          </dt>
                          <dd className={styles.detailValue}>{contact.phone_e164}</dd>
                        </div>
                      )}
                      {contact.email && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>
                            {pickLocale(uiLanguage, "Email", "ईमेल")}
                          </dt>
                          <dd className={styles.detailValue}>{contact.email}</dd>
                        </div>
                      )}
                      {contact.aliases.length > 0 && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>
                            {pickLocale(uiLanguage, "Aliases", "उपनाम")}
                          </dt>
                          <dd className={styles.detailValue}>{contact.aliases.join(", ")}</dd>
                        </div>
                      )}
                      {contact.pronunciation_hint && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>
                            {pickLocale(uiLanguage, "Pronunciation hint", "उच्चारण संकेत")}
                          </dt>
                          <dd className={styles.detailValue}>{contact.pronunciation_hint}</dd>
                        </div>
                      )}
                    </dl>
                  ) : (
                    <p className={styles.noChannelNote}>
                      {pickLocale(
                        uiLanguage,
                        "No phone number or email address saved.",
                        "कोई फ़ोन नंबर या ईमेल पता सहेजा नहीं गया है।",
                      )}
                    </p>
                  )}
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      {!isLoading && !loadError && (contacts.length > 0 || hasSearchFilter) && (
        <Card variant="quiet" className={styles.demoCard}>
          <div className={styles.demoText}>
            <h2 className={styles.demoTitle}>
              {pickLocale(uiLanguage, "Fictional demo contacts", "काल्पनिक डेमो संपर्क")}
            </h2>
            <p className={styles.demoDescription}>
              {pickLocale(
                uiLanguage,
                "Demo contacts are fictional sample recipients (marked as Demo contact) for trying AutoCore safely. They are never added automatically and are only seeded when your contact list is empty.",
                "डेमो संपर्क AutoCore को सुरक्षित रूप से आज़माने के लिए काल्पनिक नमूना प्राप्तकर्ता हैं। ये कभी स्वतः नहीं जुड़ते और केवल खाली संपर्क सूची होने पर जोड़े जाते हैं।",
              )}
            </p>
          </div>
          <Button
            variant="secondary"
            leadingIcon={<UserPlus size={18} />}
            loading={isSeedingDemo}
            onClick={handleSeedDemoContacts}
          >
            {t("contacts.seedDemoButton")}
          </Button>
        </Card>
      )}

      <Dialog
        open={formOpen}
        onClose={closeFormDialog}
        title={editingContact ? t("contacts.editButton") : t("contacts.addButton")}
        dismissible={!isSaving}
      >
        <form className={styles.dialogForm} onSubmit={handleFormSubmit} noValidate>
          {submitError && (
            <Alert
              variant="error"
              title={pickLocale(uiLanguage, "Could not save contact", "संपर्क सहेजा नहीं जा सका")}
            >
              <p>{submitError.message}</p>
              {submitError.conflicts.length > 0 && (
                <ul className={styles.conflictList}>
                  {submitError.conflicts.map((conflict, idx) => (
                    <li key={`${conflict.alias}-${idx}`}>
                      {pickLocale(
                        uiLanguage,
                        `Duplicate alias "${conflict.alias}" conflicts with ${conflict.conflicting_contact_name}.`,
                        `डुप्लीकेट उपनाम "${conflict.alias}" संपर्क ${conflict.conflicting_contact_name} से टकराता है।`,
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {submitError.hint && <p>{submitError.hint}</p>}
            </Alert>
          )}

          <TextField
            label={t("contacts.nameLabel")}
            required
            maxLength={120}
            value={formValues.name}
            error={formErrors.name}
            disabled={isSaving}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, name: nextValue }));
              if (formErrors.name) setFormErrors((prev) => ({ ...prev, name: undefined }));
            }}
            placeholder={pickLocale(uiLanguage, "For example: Priya Sharma", "उदाहरण: प्रिया शर्मा")}
          />

          <TextField
            label={t("contacts.phoneLabel")}
            type="tel"
            maxLength={32}
            value={formValues.phone}
            error={formErrors.phone}
            disabled={isSaving}
            helpText={pickLocale(
              uiLanguage,
              "Optional. Use international format like +919800000101 or a 10-digit Indian mobile number starting with 6–9.",
              "वैकल्पिक। +919800000101 जैसा अंतरराष्ट्रीय प्रारूप या 6–9 से शुरू होने वाला 10 अंकों का भारतीय मोबाइल नंबर उपयोग करें।",
            )}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, phone: nextValue }));
              if (formErrors.phone) setFormErrors((prev) => ({ ...prev, phone: undefined }));
            }}
            placeholder="+919800000101"
          />

          <TextField
            label={t("contacts.emailLabel")}
            type="email"
            maxLength={254}
            value={formValues.email}
            error={formErrors.email}
            disabled={isSaving}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, email: nextValue }));
              if (formErrors.email) setFormErrors((prev) => ({ ...prev, email: undefined }));
            }}
            placeholder="name@example.com"
          />

          <TextField
            label={t("contacts.relationshipLabel")}
            maxLength={64}
            value={formValues.relationship_label}
            error={formErrors.relationship_label}
            disabled={isSaving}
            helpText={pickLocale(
              uiLanguage,
              "Optional. Examples: son, daughter, doctor, friend.",
              "वैकल्पिक। उदाहरण: बेटा, बेटी, डॉक्टर, मित्र।",
            )}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, relationship_label: nextValue }));
              if (formErrors.relationship_label) {
                setFormErrors((prev) => ({ ...prev, relationship_label: undefined }));
              }
            }}
            placeholder="doctor"
          />

          <TextField
            label={t("contacts.aliasesLabel")}
            value={formValues.aliases}
            error={formErrors.aliases}
            disabled={isSaving}
            helpText={pickLocale(
              uiLanguage,
              "Optional. Comma-separated nicknames or Hindi/Hinglish terms (up to 10).",
              "वैकल्पिक। कॉमा से अलग निकनेम या हिंदी/हिंग्लिश शब्द (अधिकतम 10)।",
            )}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, aliases: nextValue }));
              if (formErrors.aliases) setFormErrors((prev) => ({ ...prev, aliases: undefined }));
            }}
            placeholder="beta, amma, dr meera"
          />

          <TextField
            label={t("contacts.pronunciationHintLabel")}
            maxLength={120}
            value={formValues.pronunciation_hint}
            error={formErrors.pronunciation_hint}
            disabled={isSaving}
            helpText={pickLocale(
              uiLanguage,
              "Optional phonetic guide to improve voice command contact matching.",
              "आवाज़ निर्देशों में संपर्क पहचान बेहतर बनाने के लिए वैकल्पिक उच्चारण संकेत।",
            )}
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, pronunciation_hint: nextValue }));
              if (formErrors.pronunciation_hint) {
                setFormErrors((prev) => ({ ...prev, pronunciation_hint: undefined }));
              }
            }}
            placeholder={t("contacts.pronunciationHintPlaceholder")}
          />

          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={formValues.allow_duplicate_aliases}
              disabled={isSaving}
              onChange={(event) =>
                setFormValues((prev) => ({
                  ...prev,
                  allow_duplicate_aliases: event.target.checked,
                }))
              }
            />
            <span>{t("contacts.allowDuplicateAliases")}</span>
          </label>

          <div className={styles.dialogActions}>
            <Button variant="secondary" onClick={closeFormDialog} disabled={isSaving}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" variant="primary" loading={isSaving}>
              {editingContact
                ? pickLocale(uiLanguage, "Save changes", "बदलाव सहेजें")
                : pickLocale(uiLanguage, "Save contact", "संपर्क सहेजें")}
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={Boolean(deletingContact)}
        onClose={closeDeleteDialog}
        title={t("contacts.deleteConfirmTitle")}
        dismissible={!isDeleting}
        returnFocusTo={() => searchInputRef.current}
        footer={
          <>
            <Button variant="secondary" onClick={closeDeleteDialog} disabled={isDeleting}>
              {t("common.cancel")}
            </Button>
            <Button variant="destructive" loading={isDeleting} onClick={handleConfirmDelete}>
              {t("contacts.deleteButton")}
            </Button>
          </>
        }
      >
        {deleteError && (
          <Alert
            variant="error"
            title={pickLocale(uiLanguage, "Could not delete contact", "संपर्क हटाया नहीं जा सका")}
          >
            <p>{deleteError.message}</p>
            {deleteError.hint && <p>{deleteError.hint}</p>}
          </Alert>
        )}
        <p className={styles.deletePrompt}>
          {t("contacts.deleteConfirmBody", { name: deletingContact?.name ?? "" })}
        </p>
        <p className={styles.deleteNote}>
          {pickLocale(
            uiLanguage,
            "This removes the contact from your saved directory. Future commands mentioning this person will no longer resolve to this record.",
            "यह संपर्क को आपकी सहेजी गई निर्देशिका से हटा देता है। भविष्य के निर्देशों में इस व्यक्ति का उल्लेख इस रिकॉर्ड से नहीं जुड़ेगा।",
          )}
        </p>
      </Dialog>
    </div>
  );
}
