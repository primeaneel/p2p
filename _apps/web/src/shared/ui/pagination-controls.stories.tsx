import type { Meta, StoryObj } from "@storybook/react-vite";
import * as React from "react";

import { PaginationControls } from "./pagination-controls";

const meta: Meta<typeof PaginationControls> = {
  title: "Shared/PaginationControls",
  component: PaginationControls,
};

export default meta;
type Story = StoryObj<typeof PaginationControls>;

export const Interactive: Story = {
  render: () => {
    const [page, setPage] = React.useState(2);
    return (
      <div className="max-w-md rounded-2xl border border-white/10 bg-white/5 p-4">
        <PaginationControls page={page} totalPages={5} totalItems={24} onPageChange={setPage} />
      </div>
    );
  },
};
