import type { Fine } from "@/types/circulation";

export function paymentMethodLabel(fine: Fine): string {
  if (fine.payment_method === "ONLINE") return "Online";
  if (fine.payment_method === "DESK") return "Paid at desk";
  return "Method unavailable";
}
