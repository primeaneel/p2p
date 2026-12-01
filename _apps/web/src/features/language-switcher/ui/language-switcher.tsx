"use client";

import { Button } from "@p2p/ui";
import { usePathname, useRouter } from "next/navigation";

import { SUPPORTED_LOCALES, type Locale } from "@/shared/config/i18n/settings";

export function LanguageSwitcher({ currentLocale }: { currentLocale: Locale }) {
  const pathname = usePathname();
  const router = useRouter();

  const handleSwitch = (targetLocale: Locale) => {
    if (targetLocale === currentLocale) return;
    const segments = pathname.split("/");
    if (segments.length > 1 && SUPPORTED_LOCALES.includes(segments[1] as Locale)) {
      segments[1] = targetLocale;
    } else {
      segments.splice(1, 0, targetLocale);
    }
    const nextPath = segments.join("/") || `/${targetLocale}`;
    router.push(nextPath);
  };

  return (
    <div className="inline-flex items-center rounded-xl border border-white/15 bg-white/5 p-0.5 backdrop-blur-md">
      {SUPPORTED_LOCALES.map((locale) => (
        <Button
          key={locale}
          type="button"
          size="sm"
          variant={locale === currentLocale ? "default" : "ghost"}
          className="h-7 px-2.5 text-xs uppercase"
          onClick={() => handleSwitch(locale)}
        >
          {locale}
        </Button>
      ))}
    </div>
  );
}
