import { describe, expect, it } from "vitest";

import { onScreen, parseReply, replyLength, reveal } from "./reply";

const LIST = [
  "Here are some biryanis:",
  "1. Veg Dum Biryani, Sweet Kitchen 36 · Rs 286 · 66 min - a classic",
  "",
  "2. Paneer Biryani, Spice Route · Rs 1,240 · rated 4.5 · spice 2/5",
  "3. Jeera Rice · Rs 120 · 30 min",
  "Which one should I order? Reply with its number.",
].join("\n");

const kinds = (text: string) => parseReply(onScreen(text)).map((b) => b.kind);

describe("dish options", () => {
  it("reads the server's numbered lines", () => {
    const [intro, list, question] = parseReply(onScreen(LIST));
    expect(intro).toEqual({ kind: "text", text: "Here are some biryanis:" });
    expect(list).toMatchObject({
      kind: "options",
      options: [
        { number: 1, name: "Veg Dum Biryani", restaurant: "Sweet Kitchen 36", price: "286", minutes: "66", extra: "a classic" },
        { number: 2, name: "Paneer Biryani", restaurant: "Spice Route", price: "1,240", minutes: "", extra: "rated 4.5 · spice 2/5" },
        { number: 3, name: "Jeera Rice", restaurant: "", price: "120", minutes: "30", extra: "" },
      ],
    });
    expect(question).toEqual({ kind: "text", text: "Which one should I order? Reply with its number." });
  });

  it.each([
    ["one dish has no number to reply with", "Veg Dum Biryani, Sweet Kitchen 36 · Rs 286 · 66 min"],
    ["a plain numbered list", "1. Open the app\n2. Pick a dish"],
    ["numbers that are not 1, 2, 3", "2. A, B · Rs 10 · 5 min\n3. C, D · Rs 10 · 5 min"],
    ["another shape", "1) Idli, Dosa Corner - Rs 90\n2) Vada, Dosa Corner - Rs 80"],
    ["words after the time", "1. A, B · Rs 10 · 5 min and more\n2. C, D · Rs 10 · soon"],
  ])("leaves %s as text", (_, text) => {
    expect(kinds(text)).toEqual(["text"]);
  });
});

describe("what is shown", () => {
  it("cleans the words for the screen only", () => {
    expect(onScreen("Rs 40 to Eval address, Pune (D0001). Order fd42d91a-1111-2222-3333-444455556666.")).toBe(
      "₹40 to Demo address, Pune. Order #FD42D91A.",
    );
  });

  it("types whole words, and no half bold marks or empty bullets", () => {
    const blocks = parseReply("A **very good** dosa\n- Masala");
    expect(reveal(blocks, 1)).toEqual([{ kind: "text", text: "A" }]);
    expect(reveal(blocks, 4)).toEqual([{ kind: "text", text: "A **very**" }]);
    expect(reveal(blocks, 21)).toEqual([{ kind: "text", text: "A **very good** dosa" }]);
    expect(reveal(blocks, 999)).toEqual(blocks);
  });

  it("brings in an option as a whole row", () => {
    const blocks = parseReply(onScreen(LIST));
    const intro = "Here are some biryanis:".length;
    expect(reveal(blocks, intro)).toHaveLength(1);
    const [, first] = reveal(blocks, intro + 1);
    expect(first).toMatchObject({ kind: "options", options: [{ name: "Veg Dum Biryani" }] });
    expect(reveal(blocks, replyLength(blocks))).toEqual(blocks);
    expect(reveal(blocks, 0)).toEqual([]);
  });
});
