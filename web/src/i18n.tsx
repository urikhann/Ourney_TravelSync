// English / Korean.
// Screens write the English text and wrap it: t("Join this trip") or t("{n} friends", { n: 3 }).
// In Korean the same English text is looked up in i18n.ko.ts; anything not translated yet stays English.
// The choice is saved in the browser and the whole screen re-renders when it changes (see LangProvider).
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import englishFlag from "./assets/flag-us.svg";
import koreanFlag from "./assets/flag-kr.svg";
import { KO } from "./i18n.ko";

export type Lang = "en" | "ko";
const KEY = "ts_lang";
const LANGUAGES = {
  en: { name: "English", flag: englishFlag },
  ko: { name: "한국어", flag: koreanFlag },
};

function first(): Lang {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "en" || saved === "ko") return saved;
  } catch { /* private mode */ }
  return typeof navigator !== "undefined" && navigator.language?.toLowerCase().startsWith("ko") ? "ko" : "en";
}

let current: Lang = first();

/** The language in use right now (for code outside components, e.g. date formatting). */
export const lang = () => current;
export const locale = () => (current === "ko" ? "ko-KR" : "en-US");

/** Translate one English UI text. {name} placeholders are filled from vars. */
export function t(text: string, vars?: Record<string, string | number>): string {
  let out = current === "ko" ? KO[text] ?? text : text;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m: string, k: string) => (k in vars ? String(vars[k]) : m));
  return out;
}

// Only exact, known system messages are translated. User chat and source facts stay intact.
const SYSTEM_EN = Object.fromEntries(Object.entries(KO).map(([en, ko]) => [ko, en]));
export function systemText(text: string): string {
  return current === "ko" ? t(text) : SYSTEM_EN[text] ?? text;
}

const Ctx = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({ lang: current, setLang: () => {} });

/** Wrap the app once. Changing the language re-draws every screen (keyed), so every t() call updates. */
export function LangProvider({ children }: { children: ReactNode }) {
  const [value, setValue] = useState<Lang>(current);
  const setLang = useCallback((l: Lang) => {
    current = l;
    try { localStorage.setItem(KEY, l); } catch { /* private mode */ }
    setValue(l);
  }, []);
  useEffect(() => { document.documentElement.lang = value; }, [value]);
  return <Ctx.Provider value={{ lang: value, setLang }}><div key={value} style={{ display: "contents" }}>{children}</div></Ctx.Provider>;
}

export const useLang = () => useContext(Ctx);

export function LangSwitch() {
  const { lang, setLang } = useLang();
  const dropdown = useRef<HTMLDetailsElement>(null);
  const trigger = useRef<HTMLElement>(null);
  const selected = LANGUAGES[lang];

  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      const control = dropdown.current;
      if (control?.open && !control.contains(event.target as Node)) control.open = false;
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, []);

  const close = () => {
    if (dropdown.current) dropdown.current.open = false;
    trigger.current?.focus();
  };

  return (
    <details className="lang-select" ref={dropdown}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && event.currentTarget.open) {
          event.stopPropagation();
          close();
        }
      }}>
      <summary className="lang-select-trigger" ref={trigger} aria-label={`${t("Language")} · ${selected.name}`}>
        <img src={selected.flag} alt="" className="lang-flag" />
        <span lang={lang}>{selected.name}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </summary>
      <div className="lang-select-options">
        {(["en", "ko"] as const).map((code) => (
          <button key={code} type="button" aria-pressed={lang === code} lang={code} onClick={() => {
            close();
            if (lang !== code) setLang(code);
          }}>
            <img src={LANGUAGES[code].flag} alt="" className="lang-flag" />
            <span>{LANGUAGES[code].name}</span>
            {lang === code && <Check size={14} aria-hidden="true" />}
          </button>
        ))}
      </div>
    </details>
  );
}
