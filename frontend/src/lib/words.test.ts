import { describe, expect, it } from "vitest";

import { changedFields, type ProfileFields } from "./profileChanges";
import { emptyChat, reducer } from "./chatState";
import type { Step } from "./chatState";
import { allergenLine, cartWarnings, describeStep, inRupees, speedNote, statusLine, foldedLine, withoutIds } from "./words";

describe("the trace in plain words", () => {
  it("names what happened and the result", () => {
    expect(describeStep({ name: "search_restaurants", args: {}, status: "ok", summary: "6 matches" })).toBe("Searched restaurants: 6 matches");
    expect(describeStep({ name: "add_to_cart", args: {}, status: "ok", summary: "Rs 343, 1 items" })).toBe("Added to your cart: ₹343, 1 item");
    expect(describeStep({ name: "place_order", args: {}, status: "ok", summary: "PLACED" })).toBe("Placed your order");
    expect(describeStep({ name: "get_menu", args: {}, status: "running" })).toBe("Reading the menu…");
  });

  it("says why something was blocked", () => {
    expect(describeStep({ name: "add_to_cart", args: {}, status: "failed", summary: "error ALLERGEN_CONFLICT" })).toBe(
      "Add to your cart: blocked, it contains one of your allergens",
    );
  });

  it("folds into one line without times: what was searched, else what was done last", () => {
    const step = (name: string, summary: string, status: "ok" | "failed" = "ok") => ({ name, args: {}, status, summary, ms: 700 });
    const search = step("search_restaurants", "13 restaurants, 183 dishes");
    expect(foldedLine([search])).toBe("Searched 13 restaurants, 183 dishes");
    expect(foldedLine([search, step("add_to_cart", "Rs 343, 1 items"), step("preview_order", "total Rs 343, 31 min")])).toBe(
      "Searched 13 restaurants, 183 dishes",
    );
    expect(foldedLine([step("update_cart_item", "Rs 686, 2 items"), step("preview_order", "total Rs 686, 31 min")])).toBe(
      "Prepared the preview: total ₹686, 31 min · 1 more step",
    );
    expect(foldedLine([step("search_restaurants", "0 restaurants, 0 dishes")])).toBe("Searched restaurants: no matches");
    expect(foldedLine([step("add_to_cart", "error ALLERGEN_CONFLICT", "failed")])).toBe(
      "Add to your cart: blocked, it contains one of your allergens",
    );
    expect(foldedLine([])).toBe("");
  });
});

describe("the search step", () => {
  const search = (summary: string) => describeStep({ name: "search_restaurants", args: {}, status: "ok", summary });

  it("counts restaurants and dishes, so it agrees with the count under the reply", () => {
    expect(search("2 restaurants, 15 dishes")).toBe("Searched 2 restaurants: 15 dishes");
    expect(search("1 restaurants, 1 dishes")).toBe("Searched 1 restaurant: 1 dish");
    expect(search("0 restaurants, 0 dishes")).toBe("Searched restaurants: no matches");
  });
});

describe("statusLine: only what has happened", () => {
  const ok = (name: string, summary = "ok"): Step => ({ name, args: {}, status: "ok", summary });

  it("reads the request before any tool, and stays quiet while a step speaks for itself", () => {
    expect(statusLine([])).toBe("Reading your request…");
    expect(statusLine([{ name: "search_restaurants", args: {}, status: "running" }])).toBeNull();
  });

  it("names the number of dishes after a search or a menu", () => {
    expect(statusLine([ok("search_restaurants", "2 restaurants, 15 dishes")])).toBe("Choosing from 15 dishes…");
    expect(statusLine([ok("get_menu", "24 dishes")])).toBe("Choosing from 24 dishes…");
    expect(statusLine([ok("search_restaurants", "1 restaurants, 1 dishes")])).toBe("Looking at the one dish found…");
    expect(statusLine([ok("search_restaurants", "0 restaurants, 0 dishes")])).toBe("Writing your reply…");
  });

  it("speaks of the order only after the cart or the preview changed", () => {
    expect(statusLine([ok("add_to_cart")])).toBe("Preparing your order…");
    expect(statusLine([ok("add_to_cart"), ok("preview_order")])).toBe("Preparing your order…");
    expect(statusLine([{ name: "add_to_cart", args: {}, status: "failed", summary: "error ALLERGEN_CONFLICT" }])).toBe("Writing your reply…");
    expect(statusLine([ok("view_cart")])).toBe("Writing your reply…");
  });
});

describe("inRupees", () => {
  it.each([
    ["Rs 341", "₹341"],
    ["Rs. 341 and rs.99", "₹341 and ₹99"],
    ["a total of Rs2,000.", "a total of ₹2,000."],
    ["Rs 343, over your Rs 300 budget", "₹343, over your ₹300 budget"],
  ])("shows %s as %s", (from, to) => {
    expect(inRupees(from)).toBe(to);
  });

  it.each(["₹341", "open for 2 hrs 30 min", "Mrs 2 Idli", "Rs without a number", "curs. 5"])("leaves %s alone", (text) => {
    expect(inRupees(text)).toBe(text);
  });
});

describe("withoutIds", () => {
  it.each([
    ["Veg Dum Biryani (D2118), Sweet Kitchen 36", "Veg Dum Biryani, Sweet Kitchen 36"],
    ["Try [D2118, D2200] today", "Try today"],
    ["Swap for D2118 instead", "Swap for instead"],
    ["- D1824: milder", "- milder"],
    ["From Chaat Hub (R001).", "From Chaat Hub."],
  ])("shows %s as %s", (from, to) => {
    expect(withoutIds(from)).toBe(to);
  });

  it("leaves amounts and order ids alone", () => {
    const text = "Rs 2,000, order 8f3d1234-aaaa-bbbb-cccc-1234567890ab, R&D";
    expect(withoutIds(text)).toBe(text);
  });

  it("hides an id that arrives split across two token chunks", () => {
    let state = reducer(emptyChat, { type: "send", text: "biryani" });
    for (const text of ["Veg Dum Biryani (D2", "118) and R0", "01."]) {
      state = reducer(state, { type: "event", event: "token", data: { text } });
    }
    const reply = state.items.at(-1);
    expect(reply?.kind === "assistant" ? withoutIds(reply.text) : "").toBe("Veg Dum Biryani and .");
  });
});

describe("allergenLine", () => {
  it("writes the tags in words, and nothing when there are none", () => {
    expect(allergenLine(["dairy", "tree_nut"])).toBe("Contains: dairy, tree nuts");
    expect(allergenLine([])).toBeNull();
    expect(allergenLine(undefined)).toBeNull();
  });
});

describe("changedFields", () => {
  const before: ProfileFields = { name: "", city: "Pune", address: "Pune (city centre)", diet: "veg", allergens: ["soy", "egg"], budget: 500 };

  it("sends only what changed, so a new city does not pin the old address", () => {
    expect(changedFields(before, { ...before, city: "Delhi" })).toEqual({ city: "Delhi" });
  });

  it("ignores the order of allergens and sends an emptied list", () => {
    expect(changedFields(before, { ...before, allergens: ["egg", "soy"] })).toEqual({});
    expect(changedFields(before, { ...before, allergens: [] })).toEqual({ allergens: [] });
  });
});

describe("amounts in Indian grouping", () => {
  it.each([
    ["total Rs 2310, 40 min", "total ₹2,310, 40 min"],
    ["Rs 123456, 1 items", "₹1,23,456, 1 items"],
    ["a budget of ₹2500, over", "a budget of ₹2,500, over"],
    ["Total ₹2,310 is above", "Total ₹2,310 is above"],
  ])("shows %s as %s", (from, to) => {
    expect(inRupees(from)).toBe(to);
  });
});

describe("the cart's budget warnings", () => {
  const PROFILE = "Total ₹2,310 is above your budget of ₹500.";

  it("shows the profile budget when no limit was stated in the chat", () => {
    expect(cartWarnings([PROFILE], 2310, null)).toEqual([PROFILE]);
  });

  it("shows the stated limit instead, in the preview's words", () => {
    expect(cartWarnings([PROFILE, "Closing soon."], 2310, 2000)).toEqual(["₹2,310, over your ₹2,000 budget", "Closing soon."]);
  });

  it("says nothing about money inside the stated limit", () => {
    expect(cartWarnings([PROFILE], 2310, 3000)).toEqual([]);
  });
});

describe("the demo's speed note", () => {
  it("uses the server's number, and is left out in real time", () => {
    expect(speedNote(10)).toBe("Demo: deliveries run 10x faster");
    expect([speedNote(1), speedNote(undefined)]).toEqual([null, null]);
  });
});
