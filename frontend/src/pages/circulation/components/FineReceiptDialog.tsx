import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { formatDashboardDateTime } from "@/lib/format";
import { formatInr } from "@/lib/formatCurrency";
import { paymentMethodLabel } from "@/lib/paymentMethod";
import { getFineReceipt } from "@/services/circulation";
import type { Fine } from "@/types/circulation";

import { downloadReceipt } from "./downloadReceipt";

export function FineReceiptDialog({ fine, onClose }: { fine: Fine | null; onClose: () => void }) {
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ["fine-receipt", fine?.id],
    queryFn: () => getFineReceipt(fine!.id),
    enabled: !!fine,
  });
  const receipt = query.data;
  const details = receipt && fine ? (
    <div className="space-y-4 text-sm">
      {receipt.mode === "test" ? (
        <p className="rounded-md bg-muted px-3 py-2 font-medium">Test payment · no money moved</p>
      ) : null}
      <dl className="grid grid-cols-2 gap-3">
        <div><dt className="text-muted-foreground">Student</dt><dd>{receipt.student_name}</dd></div>
        <div><dt className="text-muted-foreground">Paid on (your local time)</dt><dd>{receipt.paid_at ? formatDashboardDateTime(receipt.paid_at) : "Unavailable"}</dd></div>
        <div><dt className="text-muted-foreground">Method</dt><dd>{paymentMethodLabel({ ...fine, payment_method: receipt.payment_method })}</dd></div>
        {receipt.reference ? <div><dt className="text-muted-foreground">Razorpay payment ID</dt><dd className="break-all">{receipt.reference}</dd></div> : null}
      </dl>
      <ul className="space-y-2 border-y py-3">
        {receipt.items.map((item, index) => (
          <li key={index} className="flex justify-between gap-4">
            <div><p className="font-medium">{item.book_title}</p><p className="text-muted-foreground">{item.inventory_code} · {item.reason}</p></div>
            <span className="whitespace-nowrap">{formatInr(item.amount)}</span>
          </li>
        ))}
      </ul>
      <p className="flex justify-between font-semibold"><span>Total paid</span><span>{formatInr(receipt.total)}</span></p>
    </div>
  ) : null;

  async function handleDownload() {
    if (!receipt || !fine) return;
    setDownloadError(null);
    setDownloading(true);
    try {
      await downloadReceipt(receipt, fine);
    } catch {
      setDownloadError("Unable to download the receipt. Please try again.");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <Dialog open={!!fine} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Payment receipt</DialogTitle>
          <DialogDescription>Details of the recorded library payment.</DialogDescription>
        </DialogHeader>
        {query.isLoading ? <p>Loading receipt...</p> : null}
        {query.isError ? <p role="alert">Unable to load receipt. <Button variant="outline" size="sm" onClick={() => void query.refetch()}>Retry</Button></p> : null}
        {details}
        {downloadError ? <p role="alert" className="text-sm text-destructive">{downloadError}</p> : null}
        {details ? (
          <Button type="button" className="w-fit" onClick={() => void handleDownload()} disabled={downloading}>
            <Download aria-hidden="true" className="mr-2 size-4" />
            {downloading ? "Preparing PDF…" : "Download PDF"}
          </Button>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
