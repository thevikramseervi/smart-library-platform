import { api } from "@/services/api";
import type {
  AvailableCopyResult,
  CopyLookupResult,
  Fine,
  FineListParams,
  PaginatedResponse,
  Reservation,
  ReservationCreate,
  ReservationListParams,
  StudentActiveTransaction,
  StudentFineBalance,
  StudentSearchResult,
  Transaction,
  TransactionIssueRequest,
  TransactionListParams,
  TransactionReturnRequest,
} from "@/types/circulation";

export async function issueBook(payload: TransactionIssueRequest): Promise<Transaction> {
  const response = await api.post<Transaction>("/transactions/issue", payload);
  return response.data;
}

export async function returnBook(payload: TransactionReturnRequest): Promise<Transaction> {
  const response = await api.post<Transaction>("/transactions/return", payload);
  return response.data;
}

export async function declareLoanLost(
  transactionId: string,
  payload: { reported_on: string; replacement_charge: string },
): Promise<Transaction> {
  const response = await api.post<Transaction>(`/transactions/${transactionId}/declare-lost`, payload);
  return response.data;
}

export async function renewLoan(transactionId: string): Promise<Transaction> {
  const response = await api.post<Transaction>(`/transactions/${transactionId}/renew`);
  return response.data;
}

export async function listTransactions(
  params?: TransactionListParams,
): Promise<PaginatedResponse<Transaction>> {
  const response = await api.get<PaginatedResponse<Transaction>>("/transactions", { params });
  return response.data;
}

export async function listMyActiveTransactions(): Promise<StudentActiveTransaction[]> {
  const response = await api.get<StudentActiveTransaction[]>("/transactions/me/active");
  return response.data;
}

export async function listMyTransactions(
  params?: TransactionListParams,
): Promise<PaginatedResponse<Transaction>> {
  const response = await api.get<PaginatedResponse<Transaction>>("/transactions/me", { params });
  return response.data;
}

export async function searchStudents(q?: string): Promise<StudentSearchResult[]> {
  const response = await api.get<StudentSearchResult[]>("/circulation/students/search", {
    params: q ? { q } : undefined,
  });
  return response.data;
}

export async function listAvailableCopies(params?: {
  book_id?: string;
  q?: string;
}): Promise<AvailableCopyResult[]> {
  const response = await api.get<AvailableCopyResult[]>("/circulation/copies/available", {
    params,
  });
  return response.data;
}

export async function lookupCopyByInventoryCode(inventoryCode: string): Promise<CopyLookupResult> {
  const response = await api.get<CopyLookupResult>("/circulation/copies/lookup", {
    params: { inventory_code: inventoryCode },
  });
  return response.data;
}

export async function createReservation(payload: ReservationCreate): Promise<Reservation> {
  const response = await api.post<Reservation>("/reservations", payload);
  return response.data;
}

export async function cancelReservation(id: string): Promise<void> {
  await api.delete(`/reservations/${id}`);
}

export async function listMyReservations(): Promise<Reservation[]> {
  const response = await api.get<Reservation[]>("/reservations/me");
  return response.data;
}

export async function listReservations(
  params?: ReservationListParams,
): Promise<PaginatedResponse<Reservation>> {
  const response = await api.get<PaginatedResponse<Reservation>>("/reservations", { params });
  return response.data;
}

export async function getReservationQueue(bookId: string): Promise<Reservation[]> {
  const response = await api.get<Reservation[]>(`/reservations/queue/${bookId}`);
  return response.data;
}

export async function listMyFines(): Promise<Fine[]> {
  const response = await api.get<Fine[]>("/fines/me");
  return response.data;
}

export async function listFines(params?: FineListParams): Promise<PaginatedResponse<Fine>> {
  const response = await api.get<PaginatedResponse<Fine>>("/fines", { params });
  return response.data;
}

export async function listStudentFineBalances(params?: {
  page?: number;
  page_size?: number;
  q?: string;
}): Promise<PaginatedResponse<StudentFineBalance>> {
  const response = await api.get<PaginatedResponse<StudentFineBalance>>(
    "/fines/student-balances",
    { params },
  );
  return response.data;
}

export async function markFinePaid({ id, method }: { id: string; method: "CASH" | "DESK" }): Promise<Fine> {
  const response = await api.post<Fine>(`/fines/${id}/pay`, { payment_method: method });
  return response.data;
}

export interface FineCheckout {
  id: string;
  fine_ids: string[];
  amount_paise: number;
  status: "pending" | "paid" | "cancelled" | "expired";
  checkout_url: string | null;
  expires_at: string;
}

export interface FineCheckoutState {
  mode: "off" | "test" | "live";
  checkout: FineCheckout | null;
  blocked_by_pending_checkout?: boolean;
}

export async function getFineCheckout(): Promise<FineCheckoutState> {
  const response = await api.get<FineCheckoutState>("/fines/payments/checkout");
  return response.data;
}

export async function startFineCheckout(fineIds: string[]): Promise<FineCheckout> {
  const response = await api.post<FineCheckout>("/fines/payments/checkout", { fine_ids: fineIds });
  return response.data;
}

export async function cancelFineCheckout(id: string): Promise<FineCheckout> {
  const response = await api.post<FineCheckout>(`/fines/payments/checkout/${id}/cancel`);
  return response.data;
}

export interface FineReceipt {
  student_name: string;
  paid_at: string | null;
  payment_method: Fine["payment_method"];
  reference: string | null;
  mode?: "test" | "live" | null;
  total: string;
  items: { book_title: string; inventory_code: string; reason: string; amount: string }[];
}

export async function getFineReceipt(id: string): Promise<FineReceipt> {
  const response = await api.get<FineReceipt>(`/fines/${id}/receipt`);
  return response.data;
}

export interface StaffFinePayment {
  id: string;
  student_name: string;
  student_code: string | null;
  student_email: string;
  amount_paise: number;
  mode: "test" | "live";
  status: "pending" | "paid" | "cancelled" | "expired";
  provider_link_id: string;
  provider_payment_id: string | null;
  created_at: string;
  paid_at: string | null;
  can_recheck: boolean;
  needs_attention: boolean;
}

export async function listOnlinePayments(params: {
  page: number;
  page_size: number;
  q?: string;
  status?: StaffFinePayment["status"] | "needs_attention" | "paid_today";
  start_date?: string;
  end_date?: string;
  date_field?: "created" | "paid";
}): Promise<PaginatedResponse<StaffFinePayment>> {
  const response = await api.get<PaginatedResponse<StaffFinePayment>>("/fines/payments", { params });
  return response.data;
}

export async function recheckOnlinePayment(id: string): Promise<StaffFinePayment> {
  const response = await api.post<StaffFinePayment>(`/fines/payments/${id}/recheck`);
  return response.data;
}


export interface OnlinePaymentSummary {
  pending: number;
  needs_attention: number;
  paid_today: number;
}

export async function getOnlinePaymentSummary(): Promise<OnlinePaymentSummary> {
  const response = await api.get<OnlinePaymentSummary>("/fines/payments/summary");
  return response.data;
}


export interface StaffPaymentDetails extends StaffFinePayment {
  expires_at: string;
  items: {
    fine_id: string;
    book_title: string;
    inventory_code: string;
    reason: string;
    amount_paise: number;
    fine_paid: boolean;
  }[];
}

export async function getOnlinePayment(id: string): Promise<StaffPaymentDetails> {
  const response = await api.get<StaffPaymentDetails>(`/fines/payments/${id}`);
  return response.data;
}
