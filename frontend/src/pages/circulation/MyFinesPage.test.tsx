import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MyFinesPage } from "@/pages/circulation/MyFinesPage";
import { getFineCheckout, getFineReceipt, listMyFines, startFineCheckout } from "@/services/circulation";

vi.mock("@/services/circulation", () => ({
  listMyFines: vi.fn(),
  getFineReceipt: vi.fn(),
  getFineCheckout: vi.fn().mockResolvedValue({ mode: "off", checkout: null }),
  startFineCheckout: vi.fn(),
  cancelFineCheckout: vi.fn(),
}));

describe("MyFinesPage", () => {
  beforeEach(() => {
    vi.mocked(getFineCheckout).mockResolvedValue({ mode: "off", checkout: null });
    vi.mocked(listMyFines).mockResolvedValue([
      {
        id: "fine-unpaid",
        transaction_id: "loan-unpaid",
        student_name: "Student Reader",
        student_code: "STU-1",
        book_title: "Unpaid Book",
        inventory_code: "INV-1",
        due_at: "2026-10-01",
        amount: "12.50",
        reason: "Overdue return",
        paid: false,
        paid_at: null,
        created_at: "2026-10-03T00:00:00Z",
        is_accruing: true,
        is_capped: false,
      },
      {
        id: "fine-capped",
        transaction_id: "loan-capped",
        student_name: "Student Reader",
        student_code: "STU-1",
        book_title: "Capped Book",
        inventory_code: "INV-3",
        due_at: "2026-08-01",
        amount: "500.00",
        reason: "Overdue return",
        paid: false,
        paid_at: null,
        created_at: "2026-08-10T00:00:00Z",
        is_accruing: true,
        is_capped: true,
      },
      {
        id: "fine-replacement",
        transaction_id: "loan-lost",
        student_name: "Student Reader",
        student_code: "STU-1",
        book_title: "Lost Book",
        inventory_code: "INV-4",
        due_at: "2026-10-01",
        amount: "200.00",
        reason: "Lost book replacement charge",
        paid: false,
        paid_at: null,
        created_at: "2026-10-12T00:00:00Z",
        is_accruing: false,
        is_capped: false,
      },
      {
        id: "fine-returned",
        transaction_id: "loan-returned",
        student_name: "Student Reader",
        student_code: "STU-1",
        book_title: "Returned Book",
        inventory_code: "INV-5",
        due_at: "2026-10-01",
        amount: "50.25",
        reason: "Overdue return",
        paid: false,
        paid_at: null,
        created_at: "2026-10-12T00:00:00Z",
        is_accruing: false,
        is_capped: false,
      },
      {
        id: "fine-paid",
        transaction_id: "loan-paid",
        student_name: "Student Reader",
        student_code: "STU-1",
        book_title: "Paid Book",
        inventory_code: "INV-2",
        due_at: "2026-09-01",
        amount: "50.00",
        reason: "Overdue return",
        paid: true,
        paid_at: "2026-09-10T12:00:00Z",
        created_at: "2026-09-04T00:00:00Z",
        is_accruing: false,
        is_capped: true,
      },
    ] as never);
  });

  it("separates payable charges, active overdue fines, and paid history", async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <MyFinesPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const summary = (await screen.findByText("Total outstanding")).closest("dl")!;
    expect(within(summary).getByText("₹762.75")).toBeInTheDocument();
    expect(within(summary).getByText("₹512.50")).toBeInTheDocument();
    expect(within(summary).getByText("₹250.25")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Outstanding" })).toHaveAttribute("aria-selected", "true");

    const payable = within(screen.getByRole("region", { name: "Payable fines" }));
    expect(payable.getByText("Lost book replacement charge")).toBeInTheDocument();
    expect(payable.queryByText("Unpaid Book")).not.toBeInTheDocument();
    const active = within(screen.getByRole("region", { name: "Fines on overdue loans" }));
    expect(within(active.getByText("Unpaid Book").closest("tr")!).getByText("₹12.50")).toBeInTheDocument();
    expect(active.getByText("Maximum reached")).toBeInTheDocument();
    const cappedCard = screen.getAllByRole("article").find((card) =>
      within(card).queryByText("Capped Book"),
    )!;
    expect(within(cappedCard).getByText("Maximum reached")).toBeInTheDocument();
    expect(screen.queryByText("Paid Book")).not.toBeInTheDocument();
    expect(screen.queryByText("Total paid to date")).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Paid" }));
    const paidSummary = screen.getByText("Total paid to date").closest("dl")!;
    expect(within(paidSummary).getByText("₹50.00")).toBeInTheDocument();
    const paid = within(screen.getByRole("region", { name: "Paid fines" }));
    expect(paid.getByText("Paid Book")).toBeInTheDocument();
    expect(paid.getByText("10 Sept 2026")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Payable fines" })).not.toBeInTheDocument();
    expect(within(summary).getByText("₹762.75")).toBeInTheDocument();

    queryClient.clear();
  });

  it("shows the details of a paid receipt", async () => {
    const user = userEvent.setup();
    vi.mocked(getFineReceipt).mockResolvedValue({
      student_name: "Student Reader",
      paid_at: "2026-09-10T12:00:00Z",
      payment_method: "UPI",
      reference: "pay_Test1",
      mode: "test",
      total: "50.00",
      items: [{ book_title: "Paid Book", inventory_code: "INV-2", reason: "Overdue return", amount: "50.00" }],
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter><MyFinesPage /></MemoryRouter>
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("tab", { name: "Paid" }));
    const table = screen.getByRole("region", { name: "Paid fines" });
    await user.click(within(table).getByRole("button", { name: "View receipt" }));
    const dialog = await screen.findByRole("dialog", { name: "Payment receipt" });
    expect(await within(dialog).findByText("pay_Test1")).toBeInTheDocument();
    expect(within(dialog).getByText("UPI")).toBeInTheDocument();
    expect(within(dialog).getByText("Test payment · no money moved")).toBeInTheDocument();
    expect(within(dialog).getByText("Total paid")).toBeInTheDocument();
    queryClient.clear();
  });

  it("checks out only the selected charges and shows their total", async () => {
    const user = userEvent.setup();
    vi.mocked(getFineCheckout).mockResolvedValue({ mode: "test", checkout: null });
    vi.mocked(startFineCheckout).mockImplementation(() => new Promise(() => {}));
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <MyFinesPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const payable = within(await screen.findByRole("region", { name: "Payable fines" }));
    expect(await screen.findByRole("button", { name: "Pay online" })).toBeDisabled();
    await user.click(payable.getByRole("checkbox", { name: /select returned book/i }));
    expect(screen.getByRole("button", { name: "Pay online · ₹50.25" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Select all" }));
    await user.click(screen.getByRole("button", { name: "Pay online · ₹250.25" }));
    expect(startFineCheckout).toHaveBeenCalledWith(
      ["fine-replacement", "fine-returned"],
      expect.anything(),
    );
    queryClient.clear();
  });

  it("shows when a previous checkout needs review", async () => {
    vi.mocked(getFineCheckout).mockResolvedValue({
      mode: "live", checkout: null, blocked_by_pending_checkout: true,
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter><MyFinesPage /></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/previous online checkout needs review/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pay online" })).not.toBeInTheDocument();
    expect(screen.queryByText("Settle these charges at the circulation desk.")).not.toBeInTheDocument();
    queryClient.clear();
  });
});
