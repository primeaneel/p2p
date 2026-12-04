import { AuthGuard } from "@/features/auth-guard";
import { UserView } from "@/views";

export default function UserPage() {
  return (
    <AuthGuard>
      <UserView />
    </AuthGuard>
  );
}
