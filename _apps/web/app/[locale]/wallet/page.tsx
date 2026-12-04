import { AuthGuard } from "@/features/auth-guard";
import { WalletView } from "@/views";

export default function WalletPage() {
  return (
    <AuthGuard>
      <WalletView />
    </AuthGuard>
  );
}
