import { AuthGuard } from "@/features/auth-guard";
import { TraderView } from "@/views";

export default function TraderPage() {
  return (
    <AuthGuard>
      <TraderView />
    </AuthGuard>
  );
}
