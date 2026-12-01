import type { Meta, StoryObj } from "@storybook/react-vite";

import { OrderFsmProgress } from "./order-fsm-progress";

const meta: Meta<typeof OrderFsmProgress> = {
  title: "Entities/OrderFsmProgress",
  component: OrderFsmProgress,
};

export default meta;
type Story = StoryObj<typeof OrderFsmProgress>;

export const AllStates: Story = {
  render: () => (
    <div className="max-w-lg space-y-5">
      {(["created", "processing", "awaiting_receipt", "paid", "dispute", "cancelled"] as const).map(
        (status) => (
          <div key={status} className="space-y-1.5">
            <span className="font-mono text-xs text-slate-300">{status}</span>
            <OrderFsmProgress status={status} />
          </div>
        ),
      )}
    </div>
  ),
};
