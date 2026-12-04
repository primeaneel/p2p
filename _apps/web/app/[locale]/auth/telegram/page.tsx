import * as React from "react";

import { TelegramAuthView } from "@/views";

export default function TelegramAuthPage() {
  return (
    <React.Suspense fallback={null}>
      <TelegramAuthView />
    </React.Suspense>
  );
}
