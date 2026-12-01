import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "./button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "./dialog";
import { Input } from "./input";
import { Label } from "./label";
import { Skeleton } from "./skeleton";
import { Switch } from "./switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "./table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./tabs";

const meta: Meta = {
  title: "UI/Interactive & Data",
};

export default meta;
type Story = StoryObj;

export const DialogTabsAndTable: Story = {
  render: () => (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-4">
        <Dialog>
          <DialogTrigger asChild>
            <Button variant="glass">Open Responsive Dialog</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Arbitration Verdict</DialogTitle>
              <DialogDescription>Responsive modal on mobile (375px) & desktop.</DialogDescription>
            </DialogHeader>
            <div className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="sb-rate">Actual Rate</Label>
                <Input id="sb-rate" placeholder="100.00" />
              </div>
              <Button className="w-full">Apply Verdict</Button>
            </div>
          </DialogContent>
        </Dialog>

        <div className="flex items-center gap-2">
          <Switch id="sb-shift" defaultChecked />
          <Label htmlFor="sb-shift">Trader Online</Label>
        </div>
      </div>

      <Tabs defaultValue="table" className="w-full">
        <TabsList className="grid w-full grid-cols-2">
          <TabsTrigger value="table">Responsive Table</TabsTrigger>
          <TabsTrigger value="skeleton">Skeletons</TabsTrigger>
        </TabsList>
        <TabsContent value="table" className="pt-3">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Order</TableHead>
                <TableHead>Address</TableHead>
                <TableHead>Amount</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow>
                <TableCell className="font-mono text-xs">ord-001</TableCell>
                <TableCell className="font-mono text-xs">
                  T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb
                </TableCell>
                <TableCell>50.00 USDT</TableCell>
                <TableCell>completed</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </TabsContent>
        <TabsContent value="skeleton" className="space-y-2 pt-3">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-16 w-full" />
        </TabsContent>
      </Tabs>
    </div>
  ),
};
