import { describe, expect, it } from "vitest";

import { changedFields, type ProfileFields } from "./profileChanges";
import { describeStep, inRupees, traceHeadline } from "./words";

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

  it("sums the time", () => {
    const step = { name: "view_cart", args: {}, status: "ok" as const };
    expect(traceHeadline([{ ...step, ms: 700 }, { ...step, ms: 800 }])).toBe("2 steps · 1.5 s");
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
