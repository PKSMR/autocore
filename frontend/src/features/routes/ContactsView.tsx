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
import type { Contact, ContactCreateRequest, ContactUpdateRequest } from "../../types/autocore";
import routeStyles from "./RoutePage.module.css";
import styles from "./ContactsView.module.css";

interface ContactFormValues {
  name: string;
  phone: string;
  email: string;
  relationship_label: string;
  aliases: string;
}

interface ContactFormErrors {
  name?: string;
  phone?: string;
  email?: string;
  relationship_label?: string;
  aliases?: string;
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
};

const E164_PHONE_RE = /^\+[1-9]\d{6,14}$/;
const INDIAN_MOBILE_RE = /^[6-9]\d{9}$/;
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

function formatApiError(err: unknown, fallbackMessage: string): { message: string; hint: string | null } {
  if (err instanceof ApiError) {
    return {
      message: err.message || fallbackMessage,
      hint: err.recoveryHint,
    };
  }
  if (err instanceof Error && err.message) {
    return { message: err.message, hint: null };
  }
  return { message: fallbackMessage, hint: null };
}

function validateContactForm(values: ContactFormValues): {
  errors: ContactFormErrors;
  parsedAliases: string[];
} {
  const errors: ContactFormErrors = {};

  const trimmedName = values.name.trim();
  if (!trimmedName) {
    errors.name = "Contact name is required.";
  } else if (trimmedName.length > 120) {
    errors.name = "Contact name must be 120 characters or fewer.";
  }

  const trimmedPhone = values.phone.trim();
  if (trimmedPhone) {
    if (trimmedPhone.length > 32) {
      errors.phone = "Phone number must be 32 characters or fewer.";
    } else {
      const compactPhone = trimmedPhone.replace(/[\s\-()]/g, "");
      const validInternational = compactPhone.startsWith("+") && E164_PHONE_RE.test(compactPhone);
      const validIndianMobile = !compactPhone.startsWith("+") && INDIAN_MOBILE_RE.test(compactPhone);
      if (!validInternational && !validIndianMobile) {
        errors.phone =
          "Enter an international number like +919800000101 or a 10-digit Indian mobile number starting with 6–9.";
      }
    }
  }

  const trimmedEmail = values.email.trim();
  if (trimmedEmail) {
    if (trimmedEmail.length > 254 || /[\r\n\0]/.test(trimmedEmail)) {
      errors.email = "Email address must be 254 characters or fewer.";
    } else if (!EMAIL_RE.test(trimmedEmail)) {
      errors.email = "Enter a valid email address (for example, name@example.com).";
    }
  }

  const trimmedRelationship = values.relationship_label.trim();
  if (trimmedRelationship.length > 64) {
    errors.relationship_label = "Relationship label must be 64 characters or fewer.";
  }

  const parsedAliases = values.aliases
    .split(",")
    .map((alias) => alias.trim())
    .filter(Boolean);

  if (parsedAliases.length > 10) {
    errors.aliases = "Enter at most 10 comma-separated aliases.";
  } else if (parsedAliases.some((alias) => alias.length > 64)) {
    errors.aliases = "Each alias must be 64 characters or fewer.";
  }

  return { errors, parsedAliases };
}

function sortContactsByName(items: Contact[]): Contact[] {
  return [...items].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
}

export function ContactsView({ onBackHome }: { onBackHome: () => void }) {
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<{ message: string; hint: string | null } | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [notice, setNotice] = useState<NoticeBanner | null>(null);
  const [isSeedingDemo, setIsSeedingDemo] = useState(false);

  const [formOpen, setFormOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<Contact | null>(null);
  const [formValues, setFormValues] = useState<ContactFormValues>(EMPTY_FORM);
  const [formErrors, setFormErrors] = useState<ContactFormErrors>({});
  const [submitError, setSubmitError] = useState<{ message: string; hint: string | null } | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const [deletingContact, setDeletingContact] = useState<Contact | null>(null);
  const [deleteError, setDeleteError] = useState<{ message: string; hint: string | null } | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const searchInputRef = useRef<HTMLInputElement>(null);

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
        setLoadError(formatApiError(err, "Unable to load saved contacts."));
        setIsLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [searchQuery, reloadToken]);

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

    try {
      if (editingContact) {
        const payload: ContactUpdateRequest = {
          name: trimmedName,
          phone: trimmedPhone,
          email: trimmedEmail,
          relationship_label: trimmedRelationship,
          aliases: parsedAliases,
        };
        const updated = await autoCoreApi.updateContact(editingContact.id, payload);
        setContacts((prev) => sortContactsByName(prev.map((item) => (item.id === updated.id ? updated : item))));
        setNotice({
          variant: "success",
          title: "Contact updated",
          message: `Saved changes to ${updated.name}.`,
        });
      } else {
        const payload: ContactCreateRequest = {
          name: trimmedName,
          phone: trimmedPhone,
          email: trimmedEmail,
          relationship_label: trimmedRelationship,
          aliases: parsedAliases,
        };
        const created = await autoCoreApi.createContact(payload);
        if (searchQuery.trim() === "") {
          setContacts((prev) => sortContactsByName([...prev, created]));
        } else {
          setSearchQuery("");
        }
        setNotice({
          variant: "success",
          title: "Contact added",
          message: `${created.name} is now available for WhatsApp and email drafts.`,
        });
      }

      setFormOpen(false);
      setEditingContact(null);
      setFormValues(EMPTY_FORM);
    } catch (err) {
      setSubmitError(
        formatApiError(err, editingContact ? "Unable to save contact changes." : "Unable to add contact."),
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
        title: "Contact deleted",
        message: `Removed ${target.name} from your contacts.`,
      });
    } catch (err) {
      setDeleteError(formatApiError(err, `Unable to delete ${target.name}.`));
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
          title: "Demo contacts not added",
          message:
            "Demo contacts are only seeded when the contact list is empty. Remove existing contacts first if you want to seed the fictional demo set.",
        });
      } else {
        if (searchQuery.trim() !== "") {
          setSearchQuery("");
        }
        setContacts(sortContactsByName(seeded));
        setNotice({
          variant: "success",
          title: "Fictional demo contacts added",
          message: `Added ${seeded.length} fictional demo contact${seeded.length === 1 ? "" : "s"} for testing.`,
        });
      }
    } catch (err) {
      const formatted = formatApiError(err, "Unable to add demo contacts.");
      setNotice({
        variant: "error",
        title: "Could not add demo contacts",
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
            <h1 className={`display-section ${routeStyles.title}`}>CONTACTS</h1>
            <p className={routeStyles.subtitle}>
              Manage saved recipients used for WhatsApp and email draft preparation.
            </p>
          </div>
          <div className={styles.headerActions}>
            <Button variant="secondary" onClick={onBackHome}>
              Return to Home
            </Button>
            <Button variant="primary" leadingIcon={<Plus size={18} />} onClick={openCreateDialog}>
              Add contact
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
              Dismiss
            </Button>
          }
        >
          {notice.message}
        </Alert>
      )}

      <section aria-label="Search saved contacts">
        <div className={styles.toolbar}>
          <div className={styles.searchFieldWrap}>
            <TextField
              ref={searchInputRef}
              label="Search contacts"
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="Search name, relation, phone, email..."
            />
          </div>
          {searchQuery.length > 0 && (
            <div className={styles.searchActions}>
              <Button variant="secondary" leadingIcon={<X size={18} />} onClick={handleClearSearch}>
                Clear search
              </Button>
            </div>
          )}
        </div>
      </section>

      {!isLoading && !loadError && (
        <div className={styles.summaryRow}>
          <p className={styles.resultCount} aria-live="polite">
            {hasSearchFilter
              ? `${contacts.length} matching contact${contacts.length === 1 ? "" : "s"} for "${trimmedSearch}"`
              : `${contacts.length} saved contact${contacts.length === 1 ? "" : "s"}`}
          </p>
        </div>
      )}

      {isLoading ? (
        <LoadingState label="Loading contacts…" />
      ) : loadError ? (
        <Alert
          variant="error"
          title="Could not load contacts"
          actions={
            <Button variant="secondary" onClick={handleRetryLoad}>
              Try again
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
            title="No matching contacts"
            description={`No saved contacts matched "${trimmedSearch}". Try a different name, alias, or clear the search filter.`}
          />
        ) : (
          <EmptyState
            icon={<Users size={22} />}
            title="No saved contacts yet"
            description="Use Add contact above to save a recipient for WhatsApp and email drafts, or add fictional demo contacts below to try AutoCore safely without real personal data. Demo contacts are never added automatically."
            actions={
              <Button
                variant="secondary"
                leadingIcon={<UserPlus size={18} />}
                loading={isSeedingDemo}
                onClick={handleSeedDemoContacts}
              >
                Add demo contacts
              </Button>
            }
          />
        )
      ) : (
        <ul className={styles.contactList} aria-label="Contacts">
          {contacts.map((contact) => {
            const hasChannels = Boolean(contact.phone_e164 || contact.email);
            return (
              <li key={contact.id}>
                <Card className={styles.contactCard}>
                  <div className={styles.cardHeader}>
                    <div className={styles.identity}>
                      <h2 className={styles.contactName}>{contact.name}</h2>
                      {(contact.is_demo || contact.relationship_label) && (
                        <div className={styles.badges}>
                          {contact.is_demo && <StatusLabel variant="accent">Demo contact</StatusLabel>}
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
                        aria-label={`Edit ${contact.name}`}
                        onClick={() => openEditDialog(contact)}
                      >
                        Edit
                      </Button>
                      <Button
                        variant="destructive"
                        leadingIcon={<Trash2 size={16} />}
                        aria-label={`Delete ${contact.name}`}
                        onClick={() => openDeleteDialog(contact)}
                      >
                        Delete
                      </Button>
                    </div>
                  </div>

                  {hasChannels || contact.aliases.length > 0 ? (
                    <dl className={styles.detailsList}>
                      {contact.phone_e164 && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>Phone</dt>
                          <dd className={styles.detailValue}>{contact.phone_e164}</dd>
                        </div>
                      )}
                      {contact.email && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>Email</dt>
                          <dd className={styles.detailValue}>{contact.email}</dd>
                        </div>
                      )}
                      {contact.aliases.length > 0 && (
                        <div className={styles.detailItem}>
                          <dt className={styles.detailLabel}>Aliases</dt>
                          <dd className={styles.detailValue}>{contact.aliases.join(", ")}</dd>
                        </div>
                      )}
                    </dl>
                  ) : (
                    <p className={styles.noChannelNote}>No phone number or email address saved.</p>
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
            <h2 className={styles.demoTitle}>Fictional demo contacts</h2>
            <p className={styles.demoDescription}>
              Demo contacts are fictional sample recipients (marked as Demo contact) for trying AutoCore safely.
              They are never added automatically and are only seeded when your contact list is empty.
            </p>
          </div>
          <Button
            variant="secondary"
            leadingIcon={<UserPlus size={18} />}
            loading={isSeedingDemo}
            onClick={handleSeedDemoContacts}
          >
            Add demo contacts
          </Button>
        </Card>
      )}

      <Dialog
        open={formOpen}
        onClose={closeFormDialog}
        title={editingContact ? "Edit contact" : "Add contact"}
        dismissible={!isSaving}
      >
        <form className={styles.dialogForm} onSubmit={handleFormSubmit} noValidate>
          {submitError && (
            <Alert variant="error" title="Could not save contact">
              <p>{submitError.message}</p>
              {submitError.hint && <p>{submitError.hint}</p>}
            </Alert>
          )}

          <TextField
            label="Name"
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
            placeholder="For example: Priya Sharma"
          />

          <TextField
            label="Phone (optional)"
            type="tel"
            maxLength={32}
            value={formValues.phone}
            error={formErrors.phone}
            disabled={isSaving}
            helpText="Use international format like +919800000101 or a 10-digit Indian mobile number starting with 6–9."
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, phone: nextValue }));
              if (formErrors.phone) setFormErrors((prev) => ({ ...prev, phone: undefined }));
            }}
            placeholder="+919800000101"
          />

          <TextField
            label="Email (optional)"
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
            label="Relationship (optional)"
            maxLength={64}
            value={formValues.relationship_label}
            error={formErrors.relationship_label}
            disabled={isSaving}
            helpText="Examples: son, daughter, doctor, friend."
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
            label="Aliases (optional)"
            value={formValues.aliases}
            error={formErrors.aliases}
            disabled={isSaving}
            helpText="Comma-separated nicknames or Hindi/Hinglish terms (up to 10)."
            onChange={(event) => {
              const nextValue = event.target.value;
              setFormValues((prev) => ({ ...prev, aliases: nextValue }));
              if (formErrors.aliases) setFormErrors((prev) => ({ ...prev, aliases: undefined }));
            }}
            placeholder="beta, amma, dr meera"
          />

          <div className={styles.dialogActions}>
            <Button variant="secondary" onClick={closeFormDialog} disabled={isSaving}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={isSaving}>
              {editingContact ? "Save changes" : "Save contact"}
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={Boolean(deletingContact)}
        onClose={closeDeleteDialog}
        title="Delete contact"
        dismissible={!isDeleting}
        returnFocusTo={() => searchInputRef.current}
        footer={
          <>
            <Button variant="secondary" onClick={closeDeleteDialog} disabled={isDeleting}>
              Cancel
            </Button>
            <Button variant="destructive" loading={isDeleting} onClick={handleConfirmDelete}>
              Delete contact
            </Button>
          </>
        }
      >
        {deleteError && (
          <Alert variant="error" title="Could not delete contact">
            <p>{deleteError.message}</p>
            {deleteError.hint && <p>{deleteError.hint}</p>}
          </Alert>
        )}
        <p className={styles.deletePrompt}>
          Are you sure you want to delete <strong>{deletingContact?.name}</strong>?
        </p>
        <p className={styles.deleteNote}>
          This removes the contact from your saved directory. Future commands mentioning this person will no
          longer resolve to this record.
        </p>
      </Dialog>
    </div>
  );
}
