import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ActiveLoansPage } from "@/pages/circulation/ActiveLoansPage";
import { declareLoanLost, getReservationQueue, listTransactions, returnBook } from "@/services/circulation";

vi.mock("@/services/circulation", () => ({
  declareLoanLost: vi.fn(),
  getReservationQueue: vi.fn(),
  listTransactions: vi.fn(),
  returnBook: vi.fn(),
}));

vi.mock("@/lib/toast", () => ({
  appToast: { returned: vi.fn(), success: vi.fn() },
}));

const loan = {
  id: "loan-1",
  book_copy_id: "copy-1",
  issued_at: "2026-10-27T00:00:00Z",
  due_at: "2026-11-10T00:00:00Z",
  status: "ISSUED",
  is_overdue: false,
  fine_amount: null,
  book_copy: {
    id: "copy-1",
    book_id: "book-1",
    inventory_code: "INV-001",
    book: { title: "The Test Book" },
  },
  student: { first_name: "Sam", last_name: "Reader", student_code: "S-001" },
};

describe("ActiveLoansPage return workflow", () => {
  beforeEach(() => {
    vi.mocked(listTransactions).mockResolvedValue({
      items: [loan],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    } as never);
    vi.mocked(returnBook).mockResolvedValue(loan as never);
    vi.mocked(getReservationQueue).mockRejectedValue(new Error("Queue service unavailable"));
  });

  it("shows a desktop table and mobile cards for returnable loans", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const table = await screen.findByRole("region", { name: "Returnable active loans" });
    expect(within(table).getByRole("columnheader", { name: "Book" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "Unpaid fine" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Return" })).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(1);

    queryClient.clear();
  });

  it("shows the active-loan search status once in the results area while loading", () => {
    vi.mocked(listTransactions).mockReturnValue(new Promise(() => {}) as never);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(screen.getAllByText("Searching active loans...")).toHaveLength(1);
    expect(screen.getByText("Search by book title, student name, or inventory code.")).toBeInTheDocument();
    queryClient.clear();
  });

  it("keeps a successful return successful when the queue lookup fails", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const table = await screen.findByRole("region", { name: "Returnable active loans" });
    fireEvent.click(within(table).getByRole("button", { name: "Return" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Return" }));

    expect(
      await screen.findByText(/book was returned, but its reservation queue could not be checked/i),
    ).toBeInTheDocument();
    expect(screen.queryByText("Unable to return book.")).not.toBeInTheDocument();
    expect(returnBook).toHaveBeenCalledWith({ book_copy_id: "copy-1" });

    queryClient.clear();
  });

  it("prompts staff to issue the returned copy to the next student in the queue", async () => {
    vi.mocked(getReservationQueue).mockResolvedValue([
      {
        id: "reservation-1",
        book_id: "book-1",
        queue_position: 1,
        reservation_date: "2026-11-01T00:00:00Z",
        expiry_date: "2026-11-15T00:00:00Z",
        status: "ACTIVE",
        student: {
          id: "student-2",
          first_name: "Jane",
          last_name: "Reader",
          email: "jane@campus.edu",
          student_code: "S-002",
        },
      },
    ] as never);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const table = await screen.findByRole("region", { name: "Returnable active loans" });
    fireEvent.click(within(table).getByRole("button", { name: "Return" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Return" }));

    expect(await screen.findByRole("heading", { name: "Return complete" })).toBeInTheDocument();
    expect(screen.getByText("S-002 - Jane Reader")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Issue Book" })).toHaveAttribute(
      "href",
      "/circulation/issue",
    );

    queryClient.clear();
  });

  it("shows the current unpaid fine before confirming an overdue return", async () => {
    vi.mocked(listTransactions).mockResolvedValue({
      items: [{ ...loan, is_overdue: true, fine_amount: "30.00" }],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
    } as never);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findAllByText("₹30.00")).toHaveLength(2);
    const table = screen.getByRole("region", { name: "Returnable active loans" });
    fireEvent.click(within(table).getByRole("button", { name: "Return" }));
    expect(await screen.findByText("Unpaid overdue fine")).toBeInTheDocument();
    expect(screen.getByText(/current accrued amount/i)).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Payment method if paid now" }), { key: "ArrowDown" });
    fireEvent.keyDown(await screen.findByRole("option", { name: "Cash" }), { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Return & record payment" }));
    await waitFor(() => {
      expect(returnBook).toHaveBeenCalledWith({ book_copy_id: "copy-1", pay_fine: true, payment_method: "CASH" });
    });

    queryClient.clear();
  });

  it("requires an explicit charge decision before declaring a loan lost", async () => {
    vi.mocked(declareLoanLost).mockResolvedValue({ ...loan, status: "LOST" } as never);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ActiveLoansPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const table = await screen.findByRole("region", { name: "Returnable active loans" });
    const moreActions = within(table).getByRole("button", { name: "More actions for INV-001" });
    expect(screen.queryByRole("menuitem", { name: "Declare lost" })).not.toBeInTheDocument();
    fireEvent.keyDown(moreActions, { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Declare lost" }));
    const dialog = screen.getByRole("dialog", { name: "Declare book lost" });
    const confirm = within(dialog).getByRole("button", { name: "Confirm loss" });
    expect(within(dialog).getByLabelText("Replacement charge (₹)")).toHaveValue("");
    expect(confirm).toBeDisabled();

    const today = new Date().toISOString().slice(0, 10);
    fireEvent.click(within(dialog).getByRole("button", { name: "No replacement charge (₹0)" }));
    fireEvent.click(confirm);
    await waitFor(() => expect(declareLoanLost).toHaveBeenCalledWith("loan-1", {
      reported_on: today,
      replacement_charge: "0",
    }));
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
    queryClient.clear();
  });
});
