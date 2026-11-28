import { en, type TranslationCatalog, type TranslationKey } from "./en";
import { hi } from "./hi";

export type { TranslationCatalog, TranslationKey } from "./en";

export type UiLocale = "en" | "hi";

export const CATALOGS: Record<UiLocale, TranslationCatalog> = {
  en,
  hi,
};

export const REQUIRED_TRANSLATION_KEYS: readonly TranslationKey[] = Object.freeze(
  Object.keys(en) as TranslationKey[],
);

export function normalizeUiLocale(value: string | null | undefined): UiLocale {
  if (!value) return "en";
  const lower = value.trim().toLowerCase();
  if (lower === "hi" || lower.startsWith("hi-")) return "hi";
  return "en";
}

function interpolate(
  template: string,
  params?: Record<string, string | number>,
): string {
  if (!params) return template;
  return template.replace(/\{([a-zA-Z0-9_]+)\}/g, (full, token: string) => {
    if (Object.prototype.hasOwnProperty.call(params, token)) {
      return String(params[token]);
    }
    return full;
  });
}

export function translate(
  locale: UiLocale,
  key: TranslationKey | (string & {}),
  params?: Record<string, string | number>,
): string {
  const catalog = CATALOGS[locale] as Record<string, string> | undefined;
  const fallbackCatalog = en as Record<string, string>;
  const raw =
    (catalog && Object.prototype.hasOwnProperty.call(catalog, key) && catalog[key]) ||
    (Object.prototype.hasOwnProperty.call(fallbackCatalog, key) && fallbackCatalog[key]) ||
    key;
  return interpolate(raw, params);
}

export interface PluralForms {
  zero?: string;
  one: string;
  other: string;
}

export function pluralize(
  locale: UiLocale,
  count: number,
  forms: PluralForms,
  params?: Record<string, string | number>,
): string {
  let template: string;
  if (count === 0 && forms.zero !== undefined) {
    template = forms.zero;
  } else {
    const rule =
      typeof Intl !== "undefined" && typeof Intl.PluralRules === "function"
        ? new Intl.PluralRules(locale === "hi" ? "hi-IN" : "en-IN").select(count)
        : count === 1
          ? "one"
          : "other";
    template = rule === "one" ? forms.one : forms.other;
  }
  return interpolate(template, { count, ...params });
}

export function formatDateTime(
  value: string | Date,
  locale: UiLocale,
  timeZone?: string,
  options?: Intl.DateTimeFormatOptions,
): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) {
    return typeof value === "string" ? value : "";
  }
  const intlLocale = locale === "hi" ? "hi-IN" : "en-IN";
  const formatOptions: Intl.DateTimeFormatOptions = {
    dateStyle: "medium",
    timeStyle: "short",
    ...options,
    ...(timeZone ? { timeZone } : {}),
  };
  try {
    return new Intl.DateTimeFormat(intlLocale, formatOptions).format(date);
  } catch {
    // Fallback without custom timeZone if an unrecognized zone is passed
    const { timeZone: _ignored, ...safeOpts } = formatOptions;
    return new Intl.DateTimeFormat(intlLocale, safeOpts).format(date);
  }
}

export function formatNumber(
  value: number,
  locale: UiLocale,
  options?: Intl.NumberFormatOptions,
): string {
  const intlLocale = locale === "hi" ? "hi-IN" : "en-IN";
  try {
    return new Intl.NumberFormat(intlLocale, options).format(value);
  } catch {
    return String(value);
  }
}

export interface TranslationParityReport {
  missingInHi: string[];
  extraInHi: string[];
  emptyInEn: string[];
  emptyInHi: string[];
  placeholderMismatches: string[];
}

function extractPlaceholders(text: string): string[] {
  const matches = text.match(/\{([a-zA-Z0-9_]+)\}/g) ?? [];
  return Array.from(new Set(matches)).sort();
}

export function checkTranslationParity(): TranslationParityReport {
  const enObj = en as Record<string, string>;
  const hiObj = hi as Record<string, string>;
  const enKeys = Object.keys(enObj);
  const hiKeys = Object.keys(hiObj);

  const missingInHi: string[] = [];
  const extraInHi: string[] = [];
  const emptyInEn: string[] = [];
  const emptyInHi: string[] = [];
  const placeholderMismatches: string[] = [];

  for (const key of enKeys) {
    const enVal = enObj[key];
    if (typeof enVal !== "string" || enVal.trim().length === 0) {
      emptyInEn.push(key);
    }
    if (!Object.prototype.hasOwnProperty.call(hiObj, key)) {
      missingInHi.push(key);
      continue;
    }
    const hiVal = hiObj[key];
    if (typeof hiVal !== "string" || hiVal.trim().length === 0) {
      emptyInHi.push(key);
      continue;
    }
    const enTokens = extractPlaceholders(enVal).join(",");
    const hiTokens = extractPlaceholders(hiVal).join(",");
    if (enTokens !== hiTokens) {
      placeholderMismatches.push(key);
    }
  }

  for (const key of hiKeys) {
    if (!Object.prototype.hasOwnProperty.call(enObj, key)) {
      extraInHi.push(key);
    }
  }

  return {
    missingInHi,
    extraInHi,
    emptyInEn,
    emptyInHi,
    placeholderMismatches,
  };
}

export { en, hi };
