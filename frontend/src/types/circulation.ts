import type { BookCopyStatus } from "@/types/catalog";

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface TransactionUserSummary {
  id: string;
  first_name: string;
  last_name: string;
  email: string;
  student_code: string | null;
}

export interface TransactionBookSummary {
  id: string;
  title: string;
}

export interface TransactionCopySummary {
  id: string;
  inventory_code: string;
  book_id: string;
  book: TransactionBookSummary;
}

export interface StudentTransactionCopySummary {
  id: string;
  book_id: string;
  book: TransactionBookSummary;
}

export interface Transaction {
  id: string;
  book_copy_id: string;
  student_id: string;
  issued_by: string;
  issued_at: string;
  due_at: string;
  renewal_count: number;
  max_renewals: number;
  returned_at: string | null;
  lost_at?: string | null;
  loss_reported_on?: string | null;
  status: "ISSUED" | "RETURNED" | "LOST";
  is_overdue: boolean;
  fine_amount: string | null;
  fine_is_capped: boolean | null;
  book_copy: TransactionCopySummary;
  student: TransactionUserSummary;
  issuer: TransactionUserSummary;
}

export interface StudentActiveTransaction extends Omit<Transaction, "book_copy"> {
  book_copy: StudentTransactionCopySummary;
}

export interface TransactionIssueRequest {
  book_copy_id?: string;
  student_id?: string;
  inventory_code?: string;
  student_code?: string;
  bypass_reservation?: boolean;
}

export interface TransactionReturnRequest {
  book_copy_id?: string;
  inventory_code?: string;
  pay_fine?: boolean;
  payment_method?: "CASH" | "DESK";
}

export interface ReservationBookSummary {
  id: string;
  title: string;
}

export interface ReservationStudentSummary {
  id: string;
  first_name: string;
  last_name: string;
  student_code: string | null;
  email?: string;
}

export interface Reservation {
  id: string;
  student_id: string;
  book_id: string;
  reservation_date: string;
  expiry_date: string;
  status: "ACTIVE" | "FULFILLED" | "CANCELLED" | "EXPIRED";
  queue_position: number | null;
  book: ReservationBookSummary;
  student: ReservationStudentSummary;
}

export interface ReservationCreate {
  book_id: string;
}

export interface Fine {
  id: string;
  transaction_id: string;
  student_name: string;
  student_code: string | null;
  book_title: string;
  inventory_code: string;
  due_at: string;
  amount: string;
  reason: string;
  paid: boolean;
  paid_at: string | null;
  payment_method?: "ONLINE" | "DESK" | "CASH" | "UPI" | "CARD" | "NETBANKING" | null;
  created_at: string;
  is_accruing: boolean;
  is_capped: boolean;
  payment_pending?: boolean;
}

export interface StudentFineBalance {
  student_id: string;
  student_name: string;
  student_code: string | null;
  total_outstanding: string;
  accruing_amount: string;
  finalized_unpaid_amount: string;
  unpaid_fine_count: number;
  accruing_fine_count: number;
}

export interface StudentSearchResult {
  id: string;
  first_name: string;
  last_name: string;
  email: string;
  student_code: string | null;
}

export interface AvailableCopyResult {
  id: string;
  inventory_code: string;
  book_id: string;
  book_title: string;
  location: string | null;
}

export interface CopyLookupResult extends AvailableCopyResult {
  status: BookCopyStatus;
}

export interface TransactionListParams {
  page?: number;
  page_size?: number;
  status?: Transaction["status"];
  closed?: boolean;
  overdue?: boolean;
  student_id?: string;
  book_id?: string;
  q?: string;
}

export interface ReservationListParams {
  page?: number;
  page_size?: number;
  book_id?: string;
  status?: Reservation["status"];
}

export interface FineListParams {
  page?: number;
  page_size?: number;
  paid?: boolean;
  student_id?: string;
  q?: string;
}
