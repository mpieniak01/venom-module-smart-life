import { LoaderCircle } from "lucide-react";
import { useLanguage } from "@/lib/i18n";

export function PanelPlaceholder() {
  const { language } = useLanguage();
  return (
    <div data-smart-life-loading role="status" className="grid min-h-[45svh] place-items-center text-theme-secondary">
      <LoaderCircle aria-hidden className="size-6 motion-safe:animate-spin" />
      <span className="sr-only">{language === "pl" ? "Wczytywanie…" : language === "de" ? "Wird geladen…" : "Loading…"}</span>
    </div>
  );
}
