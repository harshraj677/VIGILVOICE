"use client";
import Image from "next/image";
import { Emblem } from "@/components/emblem";
import crest from "@/components/police-crest.png";
import { plain } from "@/lib/i18n";
import { useWords } from "@/lib/language";

/** The top left of every page: the police crest, and the name of the system in English and Kannada. */
export function Brand() {
  const { lang, t } = useWords();
  return (
    <div className="flex min-w-0 items-center gap-3">
      <Image src={crest} alt={t("Karnataka State Police")} priority className="h-12 w-auto shrink-0" />
      <Emblem className="h-10 shrink-0 max-sm:hidden" />
      <div className="min-w-0 leading-tight">
        <p className="text-lg font-bold tracking-wide text-navy">VIGILVOICE</p>
        <p className="text-xs font-medium text-muted-foreground">{t("Review of authorised prison calls")}</p>
        {lang === "en" && <p lang="kn" className="text-xs leading-tight! font-semibold text-foreground max-sm:hidden">{plain("kn", "Review of authorised prison calls")}</p>}
      </div>
    </div>
  );
}
/** The thin line under the white header. */
export const Stripe = () => <div aria-hidden className="h-1 bg-linear-to-r from-navy via-saffron to-bar" />;
