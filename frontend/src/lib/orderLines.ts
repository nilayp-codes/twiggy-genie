// The one line the chat adds when an order moves on. Written by code, in the chat's language; it is not
// sent to the model or saved, so a reload does not repeat it.

export type Lang = "en" | "hinglish" | "hi";

const LINES: Record<string, Record<Lang, string>> = {
  ACCEPTED: { en: "Your order was accepted", hinglish: "Aapka order accept ho gaya", hi: "आपका ऑर्डर स्वीकार हो गया" },
  PREPARING: { en: "Your food is being prepared", hinglish: "Aapka khaana ban raha hai", hi: "आपका खाना बन रहा है" },
  OUT_FOR_DELIVERY: { en: "Your order is on the way", hinglish: "Aapka order raaste mein hai", hi: "आपका ऑर्डर रास्ते में है" },
  DELIVERED: { en: "Your order has arrived", hinglish: "Aapka order pahunch gaya", hi: "आपका ऑर्डर पहुँच गया" },
  CANCELLED: { en: "Your order was cancelled", hinglish: "Aapka order cancel ho gaya", hi: "आपका ऑर्डर रद्द हो गया" },
};

export const toLang = (value: unknown): Lang => (value === "hinglish" || value === "hi" ? value : "en");

/** Null for a status there is nothing to say about (PLACED: the reply just said so). */
export function orderLine(status: string, lang: Lang): string | null {
  return LINES[status]?.[lang] ?? null;
}
