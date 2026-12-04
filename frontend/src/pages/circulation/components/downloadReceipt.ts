import type { FineReceipt } from "@/services/circulation";
import { formatDashboardDateTime } from "@/lib/format";
import { formatInr } from "@/lib/formatCurrency";
import { paymentMethodLabel } from "@/lib/paymentMethod";
import type { Fine } from "@/types/circulation";

export async function downloadReceipt(receipt: FineReceipt, fine: Fine) {
  const { jsPDF } = await import("jspdf");
  const pdf = new jsPDF({ unit: "mm", format: "a4" });
  const width = 1240;
  const height = 1754;
  const margin = 88;
  const contentWidth = width - margin * 2;
  const bottom = height - 150;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const canvasContext = canvas.getContext("2d");
  if (!canvasContext) throw new Error("Unable to prepare receipt.");
  const context: CanvasRenderingContext2D = canvasContext;

  const colors = {
    ink: "#182d24",
    muted: "#657a70",
    green: "#14543c",
    pale: "#edf5ef",
    border: "#dce7dd",
    paper: "#ffffff",
  };
  let y = 0;
  let page = 0;
  const isTest = receipt.mode === "test";

  function roundedBox(x: number, top: number, boxWidth: number, boxHeight: number, radius: number) {
    context.beginPath();
    context.roundRect(x, top, boxWidth, boxHeight, radius);
  }

  function text(value: string, x: number, baseline: number, font: string, color: string) {
    context.font = font;
    context.fillStyle = color;
    context.fillText(value, x, baseline);
  }

  function startPage() {
    context.fillStyle = colors.paper;
    context.fillRect(0, 0, width, height);

    context.fillStyle = colors.green;
    roundedBox(margin, 75, 68, 68, 18);
    context.fill();
    context.strokeStyle = colors.paper;
    context.lineWidth = 3;
    context.beginPath();
    context.moveTo(margin + 19, 95);
    context.lineTo(margin + 28, 95);
    context.quadraticCurveTo(margin + 34, 95, margin + 34, 102);
    context.lineTo(margin + 34, 125);
    context.quadraticCurveTo(margin + 30, 120, margin + 19, 121);
    context.closePath();
    context.moveTo(margin + 49, 95);
    context.lineTo(margin + 40, 95);
    context.quadraticCurveTo(margin + 34, 95, margin + 34, 102);
    context.lineTo(margin + 34, 125);
    context.quadraticCurveTo(margin + 38, 120, margin + 49, 121);
    context.closePath();
    context.stroke();

    text("Smart Library", margin + 86, 106, "700 30px sans-serif", colors.ink);
    text("CAMPUS KNOWLEDGE HUB", margin + 86, 133, "600 15px sans-serif", colors.muted);
    context.textAlign = "right";
    const recordLabel = isTest ? "TEST PAYMENT RECORD" : "PAYMENT RECORD";
    text(page === 0 ? recordLabel : `${recordLabel} · CONTINUED`, width - margin, 111, "600 17px sans-serif", colors.muted);
    context.textAlign = "left";
    context.strokeStyle = colors.border;
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(margin, 174);
    context.lineTo(width - margin, 174);
    context.stroke();
    y = 220;
  }

  function flushPage() {
    context.strokeStyle = colors.border;
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(margin, height - 112);
    context.lineTo(width - margin, height - 112);
    context.stroke();
    text("Smart Library · Payment receipt", margin, height - 72, "400 18px sans-serif", colors.muted);
    context.textAlign = "right";
    text(`Page ${page + 1}`, width - margin, height - 72, "400 18px sans-serif", colors.muted);
    context.textAlign = "left";
    if (page > 0) pdf.addPage();
    pdf.addImage(canvas.toDataURL("image/png"), "PNG", 0, 0, 210, 297);
    page += 1;
  }

  function ensureSpace(needed: number) {
    if (y + needed > bottom) {
      flushPage();
      startPage();
    }
  }

  function wrap(value: string, maxWidth: number, font: string): string[] {
    context.font = font;
    const lines: string[] = [];
    let line = "";
    for (const word of value.split(/\s+/)) {
      const candidate = line ? `${line} ${word}` : word;
      if (context.measureText(candidate).width <= maxWidth) {
        line = candidate;
      } else {
        if (line) lines.push(line);
        line = "";
        for (const char of word) {
          if (line && context.measureText(line + char).width > maxWidth) {
            lines.push(line);
            line = "";
          }
          line += char;
        }
      }
    }
    if (line) lines.push(line);
    return lines;
  }

  function paragraph(value: string, font: string, color: string, lineHeight = 39) {
    const lines = wrap(value, contentWidth, font);
    for (const line of lines) {
      ensureSpace(lineHeight);
      text(line, margin, y, font, color);
      y += lineHeight;
    }
  }

  function field(label: string, value: string) {
    ensureSpace(105);
    text(label.toUpperCase(), margin, y, "600 17px sans-serif", colors.muted);
    y += 42;
    paragraph(value, "600 27px sans-serif", colors.ink);
    y += 22;
  }

  startPage();
  text("Payment receipt", margin, y + 28, "700 47px sans-serif", colors.ink);
  text(isTest ? "Simulated payment · no money moved" : "A record of your library payment", margin, y + 72, "400 25px sans-serif", colors.muted);
  y += 115;

  context.fillStyle = colors.pale;
  roundedBox(margin, y, contentWidth, 142, 22);
  context.fill();
  text("TOTAL PAID", margin + 30, y + 44, "600 18px sans-serif", colors.green);
  text(formatInr(receipt.total), margin + 30, y + 105, "700 48px sans-serif", colors.green);
  y += 198;

  field("Student", receipt.student_name);
  field("Paid on · your local time", receipt.paid_at ? formatDashboardDateTime(receipt.paid_at) : "Unavailable");
  field("Payment method", paymentMethodLabel({ ...fine, payment_method: receipt.payment_method }));
  if (receipt.reference) field("Razorpay payment ID", receipt.reference);

  ensureSpace(85);
  text("Charges", margin, y, "700 30px sans-serif", colors.ink);
  y += 28;
  context.strokeStyle = colors.border;
  context.beginPath();
  context.moveTo(margin, y);
  context.lineTo(width - margin, y);
  context.stroke();
  y += 48;

  for (const item of receipt.items) {
    ensureSpace(150);
    paragraph(item.book_title, "600 27px sans-serif", colors.ink);
    paragraph(`${item.inventory_code} · ${item.reason}`, "400 22px sans-serif", colors.muted, 33);
    paragraph(formatInr(item.amount), "600 26px sans-serif", colors.green);
    y += 22;
    context.strokeStyle = colors.border;
    context.beginPath();
    context.moveTo(margin, y);
    context.lineTo(width - margin, y);
    context.stroke();
    y += 45;
  }

  ensureSpace(100);
  text("Total paid", margin, y + 10, "700 27px sans-serif", colors.ink);
  context.textAlign = "right";
  text(formatInr(receipt.total), width - margin, y + 10, "700 32px sans-serif", colors.green);
  context.textAlign = "left";
  flushPage();
  pdf.save(`library-receipt-${fine.id}.pdf`);
}
