import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Clock3, RefreshCw } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { QueryErrorState } from "@/components/ui/query-error-state";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { getApiErrorMessage } from "@/lib/apiError";
import { formatDashboardDateTime } from "@/lib/format";
import { formatInr } from "@/lib/formatCurrency";
import { useDebouncedValue } from "@/lib/hooks";
import {
  CirculationRecordCard,
  CirculationTable,
  CirculationTableHead,
  PaginationControls,
  StatusBadge,
} from "@/pages/circulation/components/CirculationShared";
import { OnlinePaymentDetails } from "@/pages/circulation/components/OnlinePaymentDetails";
import { getOnlinePaymentSummary, listOnlinePayments, recheckOnlinePayment, type StaffFinePayment } from "@/services/circulation";

function statusLabel(status: StaffFinePayment["status"]) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function PaymentStatus({ payment }: { payment: StaffFinePayment }) {
  const variant = payment.status === "paid" ? "success" : payment.status === "pending" ? "warning" : "default";
  return <StatusBadge label={payment.needs_attention ? "Needs attention" : statusLabel(payment.status)} variant={variant} />;
}

export function OnlinePayments() {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [search, setSearch] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [dateField, setDateField] = useState<"created" | "paid">("created");
  const [status, setStatus] = useState<"all" | StaffFinePayment["status"] | "needs_attention" | "paid_today">("all");
  const [selectedPaymentId, setSelectedPaymentId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const debouncedSearch = useDebouncedValue(search.trim());
  const queryClient = useQueryClient();
  const invalidDateRange = Boolean(startDate && endDate && startDate > endDate);

  const summary = useQuery({
    queryKey: ["online-payment-summary"],
    queryFn: getOnlinePaymentSummary,
  });

  const payments = useQuery({
    queryKey: ["online-payments", page, pageSize, debouncedSearch, status, startDate, endDate, dateField],
    queryFn: () => listOnlinePayments({
      page,
      page_size: pageSize,
      q: debouncedSearch || undefined,
      status: status === "all" ? undefined : status,
      start_date: startDate || undefined,
      end_date: endDate || undefined,
      date_field: dateField,
    }),
    enabled: !invalidDateRange,
  });
  const recheck = useMutation({
    mutationFn: recheckOnlinePayment,
    onMutate: () => { setMessage(null); setError(null); },
    onSuccess: (payment) => {
      setMessage(`Payment status: ${statusLabel(payment.status)}.`);
      void queryClient.invalidateQueries({ queryKey: ["online-payments"] });
      void queryClient.invalidateQueries({ queryKey: ["online-payment-summary"] });
      void queryClient.invalidateQueries({ queryKey: ["online-payment", payment.id] });
      void queryClient.invalidateQueries({ queryKey: ["fines"] });
      void queryClient.invalidateQueries({ queryKey: ["fine-student-balances"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (reason) => setError(getApiErrorMessage(reason, "Unable to check the payment.")),
  });

  const action = (payment: StaffFinePayment) => (
    <div className="flex flex-wrap gap-2">
      <Button variant="outline" size="sm" onClick={() => setSelectedPaymentId(payment.id)}>
        View details
      </Button>
      {payment.status === "pending" ? (
        <Button
          variant="outline"
          size="sm"
          disabled={!payment.can_recheck || recheck.isPending}
          onClick={() => recheck.mutate(payment.id)}
        >
          <RefreshCw className="mr-1.5 size-3.5" aria-hidden="true" />
          {recheck.isPending && recheck.variables === payment.id ? "Checking…" : "Recheck"}
        </Button>
      ) : null}
    </div>
  );

  return (
    <div className="space-y-5">
      <OnlinePaymentDetails paymentId={selectedPaymentId} onClose={() => setSelectedPaymentId(null)} />
      <p className="text-sm text-muted-foreground">
        Review online checkouts or recheck a pending payment with Razorpay.
      </p>
      <div className="space-y-2">
        <p className="text-xs text-muted-foreground">
          All online payments · Today uses UTC · Counts include test and live modes
        </p>
        {summary.isError ? (
          <QueryErrorState message="Unable to load payment summary." onRetry={() => void summary.refetch()} />
        ) : (
          <div className="grid gap-3 sm:grid-cols-3">
            {([
              { label: "Pending payments", key: "pending", icon: Clock3, hint: "Awaiting confirmation" },
              { label: "Needs attention", key: "needs_attention", icon: AlertCircle, hint: "Unresolved payments to review" },
              { label: "Paid today", key: "paid_today", icon: CheckCircle2, hint: "Confirmed today (UTC)" },
            ] as const).map(({ label, key, icon: Icon, hint }) => (
              <button
                key={key}
                type="button"
                aria-pressed={status === key}
                onClick={() => {
                  setStatus(status === key ? "all" : key);
                  setSearch("");
                  setStartDate("");
                  setEndDate("");
                  setPage(1);
                }}
                className={`flex items-start justify-between gap-3 rounded-2xl border bg-card px-4 py-4 text-left shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${status === key ? "border-primary ring-1 ring-primary" : "border-border hover:bg-accent/40"}`}
              >
                <span className="space-y-1">
                  <span className="block text-sm text-muted-foreground">{label}</span>
                  <span className="block text-2xl font-semibold tabular-nums">
                    {summary.isLoading ? "—" : summary.data?.[key] ?? "—"}
                  </span>
                  <span className="block text-xs text-muted-foreground">{hint}</span>
                </span>
                <Icon aria-hidden="true" className="size-5 text-primary" />
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_12rem]">
        <div className="space-y-2">
          <Label htmlFor="payment-search">Search online payments</Label>
          <Input
            id="payment-search"
            placeholder="Student name, code, email, or Razorpay ID"
            value={search}
            onChange={(event) => { setSearch(event.target.value); setPage(1); }}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="online-payment-status">Status</Label>
          <Select value={status} onValueChange={(value) => {
            setStatus(value as typeof status);
            setPage(1);
          }}>
            <SelectTrigger id="online-payment-status"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              <SelectItem value="pending">Pending</SelectItem>
              <SelectItem value="needs_attention">Needs attention</SelectItem>
              <SelectItem value="paid_today">Paid today (UTC)</SelectItem>
              <SelectItem value="paid">Paid</SelectItem>
              <SelectItem value="cancelled">Cancelled</SelectItem>
              <SelectItem value="expired">Expired</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>
      <div className="space-y-2">
        <p className="text-sm font-medium">Date range (UTC)</p>
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full space-y-2 sm:w-48">
            <Label htmlFor="payment-date-field">Date type</Label>
            <Select value={dateField} onValueChange={(value) => {
              setDateField(value as "created" | "paid");
              setPage(1);
            }}>
              <SelectTrigger id="payment-date-field"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="created">Checkout created</SelectItem>
                <SelectItem value="paid">Payment recorded</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            <Label htmlFor="payment-start-date">From</Label>
            <Input
              id="payment-start-date"
              type="date"
              value={startDate}
              onChange={(event) => { setStartDate(event.target.value); setPage(1); }}
              aria-invalid={invalidDateRange}
            />
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            <Label htmlFor="payment-end-date">To</Label>
            <Input
              id="payment-end-date"
              type="date"
              value={endDate}
              onChange={(event) => { setEndDate(event.target.value); setPage(1); }}
              aria-invalid={invalidDateRange}
            />
          </div>
          {(startDate || endDate) ? (
            <Button variant="outline" onClick={() => { setStartDate(""); setEndDate(""); setPage(1); }}>
              Clear dates
            </Button>
          ) : null}
        </div>
        <p className="text-xs text-muted-foreground">
          Inclusive of both UTC dates. Table times use your local time. Summary counts cover all dates.
          {dateField === "paid" && (startDate || endDate) ? " Unpaid checkouts have no payment date." : ""}
        </p>
        {invalidDateRange ? <p role="alert" className="text-sm text-destructive">From date must be on or before the to date.</p> : null}
      </div>
      {message ? <p role="status" className="text-sm text-primary">{message}</p> : null}
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
      {invalidDateRange ? null : payments.isLoading ? (
        <p className="text-sm text-muted-foreground">Loading online payments…</p>
      ) : payments.isError ? (
        <QueryErrorState message="Unable to load online payments." onRetry={() => void payments.refetch()} />
      ) : payments.data?.items.length ? (
        <>
          <CirculationTable
            ariaLabel="Online payments"
            mobileContent={payments.data.items.map((payment) => (
              <CirculationRecordCard
                key={payment.id}
                title={payment.student_name}
                subtitle={payment.student_code || payment.student_email}
                status={<PaymentStatus payment={payment} />}
                fields={[
                  { label: "Amount", value: formatInr(payment.amount_paise / 100) },
                  { label: "Created", value: formatDashboardDateTime(payment.created_at) },
                  ...(payment.paid_at ? [{ label: "Paid on", value: formatDashboardDateTime(payment.paid_at) }] : []),
                  { label: "Mode", value: payment.mode === "live" ? "Live" : "Test" },
                  { label: "Razorpay link ID", value: payment.provider_link_id, wide: true },
                  ...(payment.provider_payment_id ? [{ label: "Razorpay payment ID", value: payment.provider_payment_id, wide: true }] : []),
                  ...(payment.status === "pending" && !payment.can_recheck ? [{ label: "Recheck", value: "Unavailable in the current payment mode.", wide: true }] : []),
                ]}
                action={action(payment)}
              />
            ))}
          >
            <CirculationTableHead columns={["Student", "Amount", "Created", "Status", "Razorpay IDs", "Mode", "Action"]} />
            <tbody>
              {payments.data.items.map((payment) => (
                <tr key={payment.id} className="border-b last:border-b-0">
                  <td className="px-4 py-3"><p className="font-medium">{payment.student_name}</p><p className="text-xs text-muted-foreground">{payment.student_code || payment.student_email}</p></td>
                  <td className="px-4 py-3 whitespace-nowrap">{formatInr(payment.amount_paise / 100)}</td>
                  <td className="px-4 py-3 whitespace-nowrap">{formatDashboardDateTime(payment.created_at)}</td>
                  <td className="px-4 py-3"><PaymentStatus payment={payment} />{payment.paid_at ? <p className="mt-1 text-xs text-muted-foreground">Paid {formatDashboardDateTime(payment.paid_at)}</p> : null}</td>
                  <td className="px-4 py-3 text-xs"><p>{payment.provider_link_id}</p>{payment.provider_payment_id ? <p className="mt-1">{payment.provider_payment_id}</p> : null}</td>
                  <td className="px-4 py-3">{payment.mode === "live" ? "Live" : "Test"}</td>
                  <td className="px-4 py-3">{action(payment)}{payment.status === "pending" && !payment.can_recheck ? <p className="mt-1 text-xs text-muted-foreground">Unavailable in current mode</p> : null}</td>
                </tr>
              ))}
            </tbody>
          </CirculationTable>
          <PaginationControls
            page={payments.data.page}
            totalPages={payments.data.total_pages}
            total={payments.data.total}
            pageSize={pageSize}
            onPageChange={setPage}
            onPageSizeChange={(size) => { setPageSize(size); setPage(1); }}
          />
        </>
      ) : (
        <EmptyState icon={RefreshCw} message="No online payments found." />
      )}
    </div>
  );
}
