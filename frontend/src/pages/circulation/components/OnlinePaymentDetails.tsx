import { useQuery } from "@tanstack/react-query";

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { QueryErrorState } from "@/components/ui/query-error-state";
import { formatDashboardDateTime } from "@/lib/format";
import { formatInr } from "@/lib/formatCurrency";
import { getOnlinePayment } from "@/services/circulation";

export function OnlinePaymentDetails({ paymentId, onClose }: {
  paymentId: string | null;
  onClose: () => void;
}) {
  const query = useQuery({
    queryKey: ["online-payment", paymentId],
    queryFn: () => getOnlinePayment(paymentId!),
    enabled: paymentId !== null,
  });
  const payment = query.data;

  return (
    <Dialog open={paymentId !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Online payment details</DialogTitle>
          <DialogDescription>Charges selected for this Razorpay checkout.</DialogDescription>
        </DialogHeader>
        {query.isLoading ? <p className="text-sm text-muted-foreground">Loading payment details…</p> : null}
        {query.isError ? (
          <QueryErrorState message="Unable to load payment details." onRetry={() => void query.refetch()} />
        ) : null}
        {payment ? (
          <div className="space-y-5 text-sm">
            {payment.needs_attention ? (
              <p role="status" className="rounded-md bg-muted px-3 py-2">
                Review this checkout in Razorpay before accepting another payment for these charges.
              </p>
            ) : null}
            <dl className="grid gap-4 sm:grid-cols-2">
              <div>
                <dt className="text-muted-foreground">Student</dt>
                <dd className="font-medium">{payment.student_name}</dd>
                <dd className="text-xs text-muted-foreground">{payment.student_code || payment.student_email}</dd>
              </div>
              <div><dt className="text-muted-foreground">Checkout status</dt><dd className="font-medium capitalize">{payment.status}</dd></div>
              <div><dt className="text-muted-foreground">Amount</dt><dd className="font-semibold">{formatInr(payment.amount_paise / 100)}</dd></div>
              <div><dt className="text-muted-foreground">Mode</dt><dd className="capitalize">{payment.mode}</dd></div>
              <div><dt className="text-muted-foreground">Created</dt><dd>{formatDashboardDateTime(payment.created_at)}</dd></div>
              <div><dt className="text-muted-foreground">Expires</dt><dd>{formatDashboardDateTime(payment.expires_at)}</dd></div>
              {payment.paid_at ? <div><dt className="text-muted-foreground">Paid on</dt><dd>{formatDashboardDateTime(payment.paid_at)}</dd></div> : null}
              <div className="sm:col-span-2">
                <dt className="text-muted-foreground">Razorpay link ID</dt>
                <dd className="break-all">{payment.provider_link_id}</dd>
              </div>
              {payment.provider_payment_id ? (
                <div className="sm:col-span-2">
                  <dt className="text-muted-foreground">Razorpay payment ID</dt>
                  <dd className="break-all">{payment.provider_payment_id}</dd>
                </div>
              ) : null}
            </dl>
            <div className="space-y-3">
              <h3 className="font-semibold">Charges in this checkout</h3>
              {payment.items.length ? (
                <ul className="divide-y rounded-xl border">
                  {payment.items.map((item) => (
                    <li key={item.fine_id} className="flex flex-wrap items-start justify-between gap-2 px-4 py-3">
                      <div className="min-w-0">
                        <p className="font-medium">{item.book_title}</p>
                        <p className="text-muted-foreground">{item.inventory_code} · {item.reason}</p>
                        <p className="mt-1 text-xs text-muted-foreground">Fine currently {item.fine_paid ? "paid" : "unpaid"}</p>
                      </div>
                      <span className="font-medium tabular-nums">{formatInr(item.amount_paise / 100)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted-foreground">No charges are recorded for this checkout.</p>
              )}
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
