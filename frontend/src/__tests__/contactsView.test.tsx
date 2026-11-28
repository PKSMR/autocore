import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { ContactsView } from "../features/routes/ContactsView";
import type { Contact, Preferences } from "../types/autocore";

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

const DEMO_AMAN: Contact = {
  id: "c-demo-1",
  name: "Aman Verma (Demo)",
  phone_e164: "+919800000101",
  email: "aman.verma.demo@example.com",
  relationship_label: "son",
  aliases: ["beta", "aman"],
  is_demo: true,
  created_at: "2026-11-27T10:00:00Z",
  updated_at: "2026-11-27T10:00:00Z",
};

const REAL_PRIYA: Contact = {
  id: "c-real-1",
  name: "प्रिया शर्मा (Priya Sharma)",
  phone_e164: "+919876543210",
  email: null,
  relationship_label: "sister",
  aliases: ["didi", "priya"],
  is_demo: false,
  created_at: "2026-11-27T10:05:00Z",
  updated_at: "2026-11-27T10:05:00Z",
};

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function renderContacts(onBackHome = vi.fn()) {
  return render(
    <AccessibilityProvider>
      <ContactsView onBackHome={onBackHome} />
    </AccessibilityProvider>,
  );
}

describe("ContactsView", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows loading state, lists contacts with demo distinction, and supports Return to Home", async () => {
    const deferred = createDeferred<Contact[]>();
    const listSpy = vi.spyOn(autoCoreApi, "listContacts").mockReturnValueOnce(deferred.promise);
    const seedSpy = vi.spyOn(autoCoreApi, "seedDemoContacts");
    const onBackHome = vi.fn();
    const user = userEvent.setup();

    renderContacts(onBackHome);

    expect(screen.getByRole("heading", { level: 1, name: "CONTACTS" })).toBeInTheDocument();
    expect(screen.getByText(/Loading contacts/i)).toBeInTheDocument();
    expect(seedSpy).not.toHaveBeenCalled();

    deferred.resolve([DEMO_AMAN, REAL_PRIYA]);

    expect(await screen.findByText("Aman Verma (Demo)")).toBeInTheDocument();
    expect(screen.getByText("प्रिया शर्मा (Priya Sharma)")).toBeInTheDocument();
    expect(screen.getByText("Demo contact")).toBeInTheDocument();
    expect(screen.getByText("son")).toBeInTheDocument();
    expect(screen.getByText("beta, aman")).toBeInTheDocument();
    expect(screen.getByText("2 saved contacts")).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /Return to Home/i }));
    expect(onBackHome).toHaveBeenCalledTimes(1);
  });

  it("filters contacts via GET /contacts?q=... with AbortController and clears search", async () => {
    const listSpy = vi.spyOn(autoCoreApi, "listContacts").mockImplementation(async (q) => {
      if (q && q.trim().toLowerCase() === "aman") {
        return [DEMO_AMAN];
      }
      return [DEMO_AMAN, REAL_PRIYA];
    });

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("प्रिया शर्मा (Priya Sharma)")).toBeInTheDocument();

    const searchInput = screen.getByLabelText("Search contacts");
    await user.type(searchInput, "Aman");

    await waitFor(() => {
      expect(listSpy).toHaveBeenLastCalledWith("Aman", expect.any(AbortSignal));
    });
    expect(await screen.findByText('1 matching contact for "Aman"')).toBeInTheDocument();
    expect(screen.queryByText("प्रिया शर्मा (Priya Sharma)")).not.toBeInTheDocument();

    const clearButton = screen.getByRole("button", { name: /Clear search/i });
    await user.click(clearButton);

    await waitFor(() => {
      expect(listSpy).toHaveBeenLastCalledWith("", expect.any(AbortSignal));
    });
    expect(await screen.findByText("प्रिया शर्मा (Priya Sharma)")).toBeInTheDocument();
  });

  it("shows empty state and recovers from API load error via Try again", async () => {
    const listSpy = vi
      .spyOn(autoCoreApi, "listContacts")
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: "DB_UNAVAILABLE",
          message: "Database temporarily busy.",
          recoveryHint: "Wait a moment and retry.",
        }),
      )
      .mockResolvedValueOnce([]);

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("Could not load contacts")).toBeInTheDocument();
    expect(screen.getByText("Database temporarily busy.")).toBeInTheDocument();
    expect(screen.getByText("Wait a moment and retry.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Try again/i }));

    expect(await screen.findByText("No saved contacts yet")).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
  });

  it("validates create form fields and prevents duplicate submissions", async () => {
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([]);
    const pendingCreate = createDeferred<Contact>();
    const createSpy = vi.spyOn(autoCoreApi, "createContact").mockReturnValueOnce(pendingCreate.promise);

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("No saved contacts yet")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Add contact/i }));
    const dialog = screen.getByRole("dialog", { name: "Add contact" });

    // Empty name validation
    await user.click(within(dialog).getByRole("button", { name: "Save contact" }));
    expect(within(dialog).getByText("Contact name is required.")).toBeInTheDocument();
    expect(createSpy).not.toHaveBeenCalled();

    // Invalid phone, invalid email, and >10 aliases
    await user.type(within(dialog).getByLabelText("Full name"), "Neha");
    await user.type(within(dialog).getByLabelText("Phone number (with country code)"), "12345");
    await user.type(within(dialog).getByLabelText("Email address"), "bad-mail");
    await user.type(
      within(dialog).getByLabelText("Aliases / nicknames (comma-separated)"),
      "a1,a2,a3,a4,a5,a6,a7,a8,a9,a10,a11",
    );
    await user.click(within(dialog).getByRole("button", { name: "Save contact" }));

    expect(
      within(dialog).getByText(
        /Enter an international number like \+919800000101 or a 10-digit Indian mobile/i,
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Enter a valid email address/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/Enter at most 10 comma-separated aliases/i)).toBeInTheDocument();
    expect(createSpy).not.toHaveBeenCalled();

    // Valid phone-only (10-digit Indian mobile), clear email, fix aliases
    const phoneInput = within(dialog).getByLabelText("Phone number (with country code)");
    const emailInput = within(dialog).getByLabelText("Email address");
    const aliasesInput = within(dialog).getByLabelText("Aliases / nicknames (comma-separated)");
    await user.clear(phoneInput);
    await user.type(phoneInput, "9876501234");
    await user.clear(emailInput);
    await user.clear(aliasesInput);
    await user.type(aliasesInput, "neha, joshi");
    await user.type(within(dialog).getByLabelText("Relationship"), "friend");

    const submitBtn = within(dialog).getByRole("button", { name: "Save contact" });
    await user.click(submitBtn);
    expect(submitBtn).toBeDisabled();
    await user.click(submitBtn);
    expect(createSpy).toHaveBeenCalledTimes(1);
    expect(createSpy).toHaveBeenCalledWith({
      name: "Neha",
      phone: "9876501234",
      email: null,
      relationship_label: "friend",
      aliases: ["neha", "joshi"],
    });

    pendingCreate.resolve({
      id: "c-neha",
      name: "Neha",
      phone_e164: "+919876501234",
      email: null,
      relationship_label: "friend",
      aliases: ["neha", "joshi"],
      is_demo: false,
      created_at: "2026-11-27T11:00:00Z",
      updated_at: "2026-11-27T11:00:00Z",
    });

    expect(await screen.findByText("Contact added")).toBeInTheDocument();
    expect(screen.getByText("+919876501234")).toBeInTheDocument();
  }, 15000);

  it("allows creating email-only and name-only contacts", async () => {
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([]);
    const createSpy = vi
      .spyOn(autoCoreApi, "createContact")
      .mockResolvedValueOnce({
        id: "c-email-only",
        name: "Dr. Kabir",
        phone_e164: null,
        email: "kabir@clinic.test",
        relationship_label: null,
        aliases: [],
        is_demo: false,
        created_at: "2026-11-27T11:05:00Z",
        updated_at: "2026-11-27T11:05:00Z",
      })
      .mockResolvedValueOnce({
        id: "c-name-only",
        name: "Ramesh Uncle",
        phone_e164: null,
        email: null,
        relationship_label: null,
        aliases: [],
        is_demo: false,
        created_at: "2026-11-27T11:06:00Z",
        updated_at: "2026-11-27T11:06:00Z",
      });

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("No saved contacts yet")).toBeInTheDocument();

    // Email-only contact allowed
    await user.click(screen.getByRole("button", { name: /Add contact/i }));
    const dialog1 = screen.getByRole("dialog", { name: "Add contact" });
    await user.type(within(dialog1).getByLabelText("Full name"), "Dr. Kabir");
    await user.type(within(dialog1).getByLabelText("Email address"), "kabir@clinic.test");
    await user.click(within(dialog1).getByRole("button", { name: "Save contact" }));

    expect(createSpy).toHaveBeenNthCalledWith(1, {
      name: "Dr. Kabir",
      phone: null,
      email: "kabir@clinic.test",
      relationship_label: null,
      aliases: [],
    });
    expect(await screen.findByText("kabir@clinic.test")).toBeInTheDocument();

    // Name-only contact (neither phone nor email) allowed
    await user.click(screen.getByRole("button", { name: /Add contact/i }));
    const dialog2 = screen.getByRole("dialog", { name: "Add contact" });
    await user.type(within(dialog2).getByLabelText("Full name"), "Ramesh Uncle");
    await user.click(within(dialog2).getByRole("button", { name: "Save contact" }));

    expect(createSpy).toHaveBeenNthCalledWith(2, {
      name: "Ramesh Uncle",
      phone: null,
      email: null,
      relationship_label: null,
      aliases: [],
    });
    expect(await screen.findByText("No phone number or email address saved.")).toBeInTheDocument();
  }, 15000);

  it("edits an existing contact and preserves form on API error", async () => {
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([REAL_PRIYA]);
    const updateSpy = vi
      .spyOn(autoCoreApi, "updateContact")
      .mockRejectedValueOnce(
        new ApiError({
          status: 422,
          code: "VALIDATION_ERROR",
          message: "Phone number could not be normalized.",
        }),
      )
      .mockResolvedValueOnce({
        ...REAL_PRIYA,
        name: "Priya Verma",
        email: "priya@example.com",
      });

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("प्रिया शर्मा (Priya Sharma)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Edit प्रिया शर्मा/i }));
    const dialog = screen.getByRole("dialog", { name: "Edit contact" });

    const nameInput = within(dialog).getByLabelText("Full name") as HTMLInputElement;
    expect(nameInput.value).toBe("प्रिया शर्मा (Priya Sharma)");

    await user.clear(nameInput);
    await user.type(nameInput, "Priya Verma");
    await user.type(within(dialog).getByLabelText("Email address"), "priya@example.com");

    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText("Could not save contact")).toBeInTheDocument();
    expect(within(dialog).getByText("Phone number could not be normalized.")).toBeInTheDocument();
    expect((within(dialog).getByLabelText("Full name") as HTMLInputElement).value).toBe("Priya Verma");

    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(updateSpy).toHaveBeenLastCalledWith("c-real-1", {
        name: "Priya Verma",
        phone: "+919876543210",
        email: "priya@example.com",
        relationship_label: "sister",
        aliases: ["didi", "priya"],
      });
    });

    expect(await screen.findByText("Contact updated")).toBeInTheDocument();
    expect(screen.getByText("Priya Verma")).toBeInTheDocument();
  }, 15000);

  it("requires confirmation before deleting a contact and prevents duplicate delete requests", async () => {
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([DEMO_AMAN, REAL_PRIYA]);
    const deleteDeferred = createDeferred<void>();
    const deleteSpy = vi.spyOn(autoCoreApi, "deleteContact").mockReturnValueOnce(deleteDeferred.promise);

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("Aman Verma (Demo)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Delete Aman Verma \(Demo\)/i }));
    const dialog = screen.getByRole("dialog", { name: /Delete contact\?/i });
    expect(within(dialog).getByText(/Delete “Aman Verma \(Demo\)” from your local contacts\?/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleteSpy).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Delete Aman Verma \(Demo\)/i }));
    const confirmDialog = screen.getByRole("dialog", { name: /Delete contact\?/i });
    const confirmBtn = within(confirmDialog).getByRole("button", { name: "Delete contact" });
    await user.click(confirmBtn);
    expect(confirmBtn).toBeDisabled();
    await user.click(confirmBtn);

    expect(deleteSpy).toHaveBeenCalledTimes(1);
    expect(deleteSpy).toHaveBeenCalledWith("c-demo-1");

    deleteDeferred.resolve(undefined);

    expect(await screen.findByText("Contact deleted")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2, name: "Aman Verma (Demo)" })).not.toBeInTheDocument();
    expect(screen.getByText("प्रिया शर्मा (Priya Sharma)")).toBeInTheDocument();
  });

  it("seeds fictional demo contacts when empty and shows empty-list notice when backend returns []", async () => {
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([]);
    const seedSpy = vi
      .spyOn(autoCoreApi, "seedDemoContacts")
      .mockResolvedValueOnce([DEMO_AMAN])
      .mockResolvedValueOnce([]);

    const user = userEvent.setup();
    renderContacts();

    expect(await screen.findByText("No saved contacts yet")).toBeInTheDocument();
    expect(seedSpy).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Add demo contacts/i }));

    expect(seedSpy).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Fictional demo contacts added")).toBeInTheDocument();
    expect(screen.getByText("Aman Verma (Demo)")).toBeInTheDocument();
    expect(screen.getByText("Demo contact")).toBeInTheDocument();

    // Now list is populated; clicking Add demo contacts receives [] from backend
    await user.click(screen.getByRole("button", { name: /Add demo contacts/i }));

    expect(seedSpy).toHaveBeenCalledTimes(2);
    expect(await screen.findByText("Demo contacts not added")).toBeInTheDocument();
    expect(
      screen.getByText(/Demo contacts are only seeded when the contact list is empty/i),
    ).toBeInTheDocument();
  });
});
