import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { getApiErrorMessage } from "@/lib/apiError";
import { appToast } from "@/lib/toast";
import { declareLoanLost } from "@/services/circulation";
import type { Transaction } from "@/types/circulation";

export function DeclareLostDialog({
  loan,
  todayUtc,
  onClose,
}: {
  loan: Transaction;
  todayUtc: string;
  onClose: () => void;
}) {
  const [reportedOn, setReportedOn] = useState(todayUtc);
  const [charge, setCharge] = useState("");
  const queryClient = useQueryClient();
  const issuedOn = new Date(loan.issued_at).toISOString().slice(0, 10);
  const canSubmit = /^\d{1,8}(\.\d{1,2})?$/.test(charge) &&
    reportedOn >= issuedOn && reportedOn <= todayUtc;

  const mutation = useMutation({
    mutationFn: () => declareLoanLost(loan.id, {
      reported_on: reportedOn,
      replacement_charge: charge,
    }),
    onSuccess: () => {
      for (const key of [
        ["transactions"], ["circulation", "copies"], ["fines"], ["fine-student-balances"],
        ["dashboard"], ["notifications"], ["book-copies"], ["books"], ["reports"],
      ]) {
        void queryClient.invalidateQueries({ queryKey: key });
      }
      appToast.success("Book declared lost. Loan closed.");
      onClose();
    },
  });

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !mutation.isPending) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Declare book lost</DialogTitle>
          <DialogDescription>
            This closes the loan for {loan.student.first_name} {loan.student.last_name} and marks
            {" "}{loan.book_copy.book.title} ({loan.book_copy.inventory_code}) as lost.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (canSubmit && !mutation.isPending) mutation.mutate();
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="loss-report-date">Date reported (UTC)</Label>
            <Input
              id="loss-report-date"
              type="date"
              min={issuedOn}
              max={todayUtc}
              value={reportedOn}
              required
              disabled={mutation.isPending}
              onChange={(event) => setReportedOn(event.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Any overdue fine is finalized through this date.
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="replacement-charge">Replacement charge (₹)</Label>
            <Input
              id="replacement-charge"
              type="text"
              inputMode="decimal"
              value={charge}
              required
              disabled={mutation.isPending}
              onChange={(event) => setCharge(event.target.value)}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={mutation.isPending}
              aria-pressed={charge === "0"}
              onClick={() => setCharge("0")}
            >
              No replacement charge (₹0)
            </Button>
          </div>
          {mutation.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {getApiErrorMessage(mutation.error, "Unable to declare this book lost.")}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={mutation.isPending}>
              Cancel
            </Button>
            <Button type="submit" variant="destructive" disabled={!canSubmit || mutation.isPending}>
              {mutation.isPending ? "Recording loss..." : "Confirm loss"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
