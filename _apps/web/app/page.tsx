import { redirect } from "next/navigation";

import { DEFAULT_LOCALE } from "@/shared/config/i18n/settings";

export default function RootPage() {
  redirect(`/${DEFAULT_LOCALE}`);
}
