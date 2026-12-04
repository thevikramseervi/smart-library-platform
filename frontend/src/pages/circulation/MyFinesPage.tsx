import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { IndianRupee } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryErrorState } from "@/components/ui/query-error-state";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { getApiErrorMessage } from "@/lib/apiError";
import { formatDate } from "@/lib/format";
import { formatInr } from "@/lib/formatCurrency";
import { paymentMethodLabel } from "@/lib/paymentMethod";
import {
  CirculationPageHeader,
  CirculationRecordCard,
  CirculationTable,
  CirculationTableHead,
} from "@/pages/circulation/components/CirculationShared";
import {
  cancelFineCheckout,
  getFineCheckout,
  listMyFines,
  startFineCheckout,
  type FineCheckoutState,
} from "@/services/circulation";
import { FineReceiptDialog } from "@/pages/circulation/components/FineReceiptDialog";
import type { Fine } from "@/types/circulation";

function sumFineCents(fines: Fine[]) {
  return fines.reduce((total, fine) => {
    const cents = Math.round(Number(fine.amount) * 100);
    return total + (Number.isFinite(cents) ? cents : 0);
  }, 0);
}

function FineList({
  fines,
  label,
  view,
  selection,
}: {
  fines: Fine[];
  label: string;
  view: "payable" | "active" | "paid";
  selection?: { ids: Set<string>; toggle: (id: string) => void; disabled: boolean };
}) {
  const [receiptFine, setReceiptFine] = useState<Fine | null>(null);
  const dateLabel = view === "active" ? "Due date" : view === "paid" ? "Paid on" : null;
  function fineDate(fine: Fine) {
    const date = view === "active" ? fine.due_at : fine.paid_at;
    return date ? formatDate(date) : "—";
  }

  function selector(fine: Fine) {
    if (!selection) return null;
    return (
      <label className="inline-flex min-h-8 items-center gap-2">
        <input
          type="checkbox"
          aria-label={`Select ${fine.book_title}, ${fine.reason}, ${formatInr(fine.amount)}`}
          className="size-4 accent-primary"
          checked={selection.ids.has(fine.id)}
          onChange={() => selection.toggle(fine.id)}
          disabled={selection.disabled || Number(fine.amount) <= 0}
        />
        <span className="md:sr-only">Select</span>
      </label>
    );
  }

  return (
    <>
    <CirculationTable
      ariaLabel={label}
      mobileContent={fines.map((fine) => (
        <CirculationRecordCard
          key={fine.id}
          title={fine.book_title}
          action={view === "paid" ? <Button variant="outline" size="sm" onClick={() => setReceiptFine(fine)}>View receipt</Button> : selector(fine)}
          subtitle={fine.inventory_code}
          fields={[
            { label: "Amount", value: formatInr(fine.amount) },
            ...(dateLabel ? [{ label: dateLabel, value: fineDate(fine) }] : []),
            ...(view === "paid" ? [{ label: "Payment method", value: paymentMethodLabel(fine) }] : []),
            {
              label: "Charge",
              value: fine.reason,
              wide: view !== "payable",
            },
          ]}
          status={view === "active" && fine.is_capped ? (
            <span className="rounded-full bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
              Maximum reached
            </span>
          ) : undefined}
        />
      ))}
    >
      <CirculationTableHead columns={[...(selection ? ["Select"] : []), "Book / copy", "Charge", ...(dateLabel ? [dateLabel] : []), ...(view === "paid" ? ["Payment method"] : []), "Amount", ...(view === "paid" ? ["Receipt"] : [])]} />
      <tbody>
        {fines.map((fine) => (
          <tr key={fine.id} className="border-b last:border-b-0">
            {selection ? <td className="w-12 px-4 py-3">{selector(fine)}</td> : null}
            <td className="px-4 py-3">
              <p className="font-medium">{fine.book_title}</p>
              <p className="text-xs text-muted-foreground">{fine.inventory_code}</p>
            </td>
            <td className="px-4 py-3">
              {fine.reason}
              {view === "active" && fine.is_capped ? (
                <p className="mt-1 text-xs font-medium text-muted-foreground">Maximum reached</p>
              ) : null}
            </td>
            {dateLabel ? <td className="px-4 py-3">{fineDate(fine)}</td> : null}
            {view === "paid" ? <td className="px-4 py-3">{paymentMethodLabel(fine)}</td> : null}
            <td className="whitespace-nowrap px-4 py-3 font-medium tabular-nums">{formatInr(fine.amount)}</td>
            {view === "paid" ? <td className="px-4 py-3"><Button variant="outline" size="sm" onClick={() => setReceiptFine(fine)}>View receipt</Button></td> : null}
          </tr>
        ))}
      </tbody>
    </CirculationTable>
    <FineReceiptDialog fine={receiptFine} onClose={() => setReceiptFine(null)} />
    </>
  );
}

export function MyFinesPage() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const checkoutQuery = useQuery({
    queryKey: ["fines", "checkout"],
    queryFn: getFineCheckout,
    refetchInterval: (query) => query.state.data?.checkout?.status === "pending" ? 8_000 : false,
  });
  const checkoutState = checkoutQuery.data;
  const checkout = checkoutState?.checkout;
  const paidCheckoutId = checkout?.status === "paid" ? checkout.id : null;
  useEffect(() => {
    if (!paidCheckoutId) return;
    void queryClient.invalidateQueries({ queryKey: ["fines", "me"] });
    void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    void queryClient.invalidateQueries({ queryKey: ["notifications"] });
  }, [paidCheckoutId, queryClient]);

  const startPayment = useMutation({
    mutationFn: startFineCheckout,
    onMutate: () => queryClient.cancelQueries({ queryKey: ["fines", "checkout"] }),
    onSuccess: (current) => {
      queryClient.setQueryData<FineCheckoutState>(["fines", "checkout"], (previous) =>
        previous ? { ...previous, checkout: current } : previous,
      );
      setSelected(new Set());
      if (current.checkout_url) window.location.assign(current.checkout_url);
    },
    onError: () => {
      void queryClient.invalidateQueries({ queryKey: ["fines", "checkout"] });
      void queryClient.invalidateQueries({ queryKey: ["fines", "me"] });
    },
  });
  const cancelPayment = useMutation({
    mutationFn: cancelFineCheckout,
    onMutate: () => queryClient.cancelQueries({ queryKey: ["fines", "checkout"] }),
    onSuccess: (current) => {
      queryClient.setQueryData<FineCheckoutState>(["fines", "checkout"], (previous) =>
        previous ? { ...previous, checkout: current } : previous,
      );
    },
    onError: () => {
      void queryClient.invalidateQueries({ queryKey: ["fines", "checkout"] });
    },
  });
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["fines", "me"],
    queryFn: listMyFines,
  });
  const fines = data ?? [];
  const payable = fines.filter((fine) => !fine.paid && !fine.is_accruing);
  const active = fines.filter((fine) => !fine.paid && fine.is_accruing);
  const paid = fines.filter((fine) => fine.paid).sort((a, b) => {
    const aTime = a.paid_at ? Date.parse(a.paid_at) : Number.NaN;
    const bTime = b.paid_at ? Date.parse(b.paid_at) : Number.NaN;
    if (!Number.isFinite(aTime)) return Number.isFinite(bTime) ? 1 : 0;
    if (!Number.isFinite(bTime)) return -1;
    return bTime - aTime;
  });
  const payableCents = sumFineCents(payable);
  const activeCents = sumFineCents(active);
  const checkoutBlocked = checkoutState?.blocked_by_pending_checkout;
  const canPayOnline = Boolean(checkoutState && checkoutState.mode !== "off" && !checkoutBlocked);
  const pending = checkout?.status === "pending";
  const eligible = payable.filter((fine) => Number(fine.amount) > 0);
  const selectedFines = eligible.filter((fine) => selected.has(fine.id));
  const onlineMinimumCents = 100;
  const selectedCents = sumFineCents(selectedFines);
  const belowOnlineMinimum = sumFineCents(eligible) < onlineMinimumCents;
  const paymentError = startPayment.error ?? cancelPayment.error;

  function toggleFine(id: string) {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <section className="space-y-6">
      <CirculationPageHeader
        title="My Fines"
        description="Review your outstanding charges and payment history."
      />

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading fines...</p>
      ) : isError ? (
        <QueryErrorState message="Unable to load fines." onRetry={() => void refetch()} />
      ) : (
        <>
          <dl className="grid gap-4 rounded-2xl border border-border bg-card px-5 py-4 sm:grid-cols-3 sm:items-center">
            <div>
              <dt className="text-sm font-medium text-muted-foreground">Payable now</dt>
              <dd className="mt-1 text-2xl font-semibold tracking-tight tabular-nums">
                {formatInr(payableCents / 100)}
              </dd>
            </div>
            <div className="grid grid-cols-2 gap-4 border-t border-border pt-3 sm:col-span-2 sm:border-l sm:border-t-0 sm:pl-5 sm:pt-0">
              <div>
                <dt className="text-sm text-muted-foreground">On overdue loans</dt>
                <dd className="mt-1 font-medium tabular-nums">{formatInr(activeCents / 100)}</dd>
              </div>
              <div>
                <dt className="text-sm text-muted-foreground">Total outstanding</dt>
                <dd className="mt-1 font-semibold tabular-nums">{formatInr((payableCents + activeCents) / 100)}</dd>
              </div>
            </div>
          </dl>

          <Tabs defaultValue="outstanding">
            <TabsList aria-label="Fine status" className="w-fit max-w-full">
              <TabsTrigger value="outstanding">Outstanding</TabsTrigger>
              <TabsTrigger value="paid">Paid</TabsTrigger>
            </TabsList>
            <TabsContent value="outstanding" className="space-y-6">
              {paidCheckoutId && checkout ? (
                <p role="status" className="text-sm font-medium text-primary">
                  Last confirmed online payment · {formatInr(checkout.amount_paise / 100)}
                  {checkoutState?.mode === "test" ? " (test)" : ""}
                </p>
              ) : null}
              {payable.length ? (
                <section aria-labelledby="payable-fines" className="space-y-3">
                  <h2 id="payable-fines" className="text-lg font-semibold">Payable now</h2>
                  {canPayOnline && !belowOnlineMinimum && !pending ? (
                    <div className="flex flex-wrap items-center gap-3">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={startPayment.isPending}
                        onClick={() => setSelected(new Set(
                          selectedFines.length === eligible.length ? [] : eligible.map((fine) => fine.id),
                        ))}
                      >
                        {selectedFines.length === eligible.length ? "Clear selection" : "Select all"}
                      </Button>
                      <Button
                        size="sm"
                        disabled={selectedCents < onlineMinimumCents || startPayment.isPending || checkoutQuery.isError}
                        onClick={() => startPayment.mutate(selectedFines.map((fine) => fine.id))}
                      >
                        {startPayment.isPending
                          ? "Opening checkout…"
                          : `Pay online${selectedFines.length ? ` · ${formatInr(selectedCents / 100)}` : ""}`}
                      </Button>
                      {checkoutState?.mode === "test" ? (
                        <span className="text-xs text-muted-foreground">Test payment · no money moves</span>
                      ) : null}
                      {selectedCents > 0 && selectedCents < onlineMinimumCents ? (
                        <p className="text-sm text-muted-foreground">Select charges totalling at least ₹1.00.</p>
                      ) : null}
                    </div>
                  ) : null}
                  {pending && checkout ? (
                    <div className="space-y-2 rounded-xl border border-border bg-card px-4 py-3">
                      <p className="text-sm font-medium" role="status">
                        Checkout open · {formatInr(checkout.amount_paise / 100)}
                        {checkoutState?.mode === "test" ? " (test)" : ""}
                      </p>
                      <p className="text-sm text-muted-foreground">
                        This balance updates after Razorpay confirms payment.
                      </p>
                      <div className="flex flex-wrap gap-2">
                        {checkout.checkout_url && !cancelPayment.isPending ? (
                          <Button size="sm" asChild><a href={checkout.checkout_url}>Continue payment</a></Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={cancelPayment.isPending}
                          onClick={() => cancelPayment.mutate(checkout.id)}
                        >
                          {cancelPayment.isPending ? "Cancelling…" : "Cancel checkout"}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                  {checkoutQuery.isError ? (
                    <QueryErrorState
                      message="Unable to check online payment status."
                      onRetry={() => void checkoutQuery.refetch()}
                    />
                  ) : null}
                  {paymentError ? (
                    <p role="alert" className="text-sm text-destructive">
                      {getApiErrorMessage(paymentError, "Unable to complete the checkout request.")}
                    </p>
                  ) : null}
                  {checkoutBlocked ? (
                    <p role="status" className="text-sm text-muted-foreground">
                      A previous online checkout needs review. Contact the circulation desk.
                    </p>
                  ) : null}
                  {!pending && !checkoutBlocked && !checkoutQuery.isError
                    && (checkoutState?.mode === "off" || (canPayOnline && belowOnlineMinimum)) ? (
                    <p className="text-sm text-muted-foreground">
                      {canPayOnline
                        ? "Online payments start at ₹1.00. Settle this balance at the circulation desk."
                        : "Settle these charges at the circulation desk."}
                    </p>
                  ) : null}
                  <FineList
                    fines={payable}
                    label="Payable fines"
                    view="payable"
                    selection={canPayOnline && !pending && !belowOnlineMinimum ? {
                      ids: selected,
                      toggle: toggleFine,
                      disabled: startPayment.isPending || checkoutQuery.isError,
                    } : undefined}
                  />
                </section>
              ) : null}
              {active.length ? (
                <section aria-labelledby="return-required" className="space-y-3">
                  <h2 id="return-required" className="text-lg font-semibold">Return required</h2>
                  <p className="text-sm text-muted-foreground">
                    These amounts may change until you return the book or staff confirms it is lost.
                  </p>
                  <FineList fines={active} label="Fines on overdue loans" view="active" />
                </section>
              ) : null}
              {!payable.length && !active.length ? (
                <EmptyState icon={IndianRupee} message="You have no outstanding fines." />
              ) : null}
            </TabsContent>
            <TabsContent value="paid" className="space-y-4">
              <dl className="rounded-2xl border border-border bg-card px-5 py-4">
                <dt className="text-sm font-medium text-muted-foreground">Total paid to date</dt>
                <dd className="mt-1 text-2xl font-semibold tracking-tight tabular-nums">
                  {formatInr(sumFineCents(paid) / 100)}
                </dd>
              </dl>
              {paid.length ? (
                <FineList fines={paid} label="Paid fines" view="paid" />
              ) : (
                <EmptyState icon={IndianRupee} message="No payments recorded yet." />
              )}
            </TabsContent>
          </Tabs>
        </>
      )}
    </section>
  );
}
