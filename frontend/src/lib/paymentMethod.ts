import type { Fine } from "@/types/circulation";

export function paymentMethodLabel(fine: Fine): string {
  if (fine.payment_method === "UPI") return "UPI";
  if (fine.payment_method === "CARD") return "Card";
  if (fine.payment_method === "NETBANKING") return "Net banking";
  if (fine.payment_method === "ONLINE") return "Online";
  if (fine.payment_method === "CASH") return "Cash";
  if (fine.payment_method === "DESK") return "Paid at desk";
  return "Method unavailable";
}
