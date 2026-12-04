import { AuthGuard } from "@/features/auth-guard";
import { AdminView } from "@/views";

export default function AdminPage() {
  return (
    <AuthGuard>
      <AdminView />
    </AuthGuard>
  );
}
