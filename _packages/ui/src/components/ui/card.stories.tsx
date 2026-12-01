import type { Meta, StoryObj } from "@storybook/react-vite";

import { Badge } from "./badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./card";
import { GlassPanel } from "./glass-panel";

const meta: Meta<typeof Card> = {
  title: "UI/Card & GlassPanel",
  component: Card,
};

export default meta;
type Story = StoryObj<typeof Card>;

export const OrderSummaryCard: Story = {
  render: () => (
    <div className="grid gap-4 sm:grid-cols-2">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div>
            <CardTitle>Order #ord-001</CardTitle>
            <CardDescription>SBP / NSPK Payment</CardDescription>
          </div>
          <Badge variant="success">paid</Badge>
        </CardHeader>
        <CardContent className="text-sm text-slate-200">1500.00 RUB → 15.150000 USDT</CardContent>
      </Card>

      <GlassPanel className="p-6">
        <h3 className="text-base font-semibold text-white">Liquid Glass Panel</h3>
        <p className="mt-1 text-sm text-slate-300">
          Adaptive glass container with blur and subtle border highlight.
        </p>
      </GlassPanel>
    </div>
  ),
};
