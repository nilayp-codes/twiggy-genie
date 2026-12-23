import { describe, expect, it } from "vitest";

import { firstProblem, SIGNUP_FIELDS, summaryPath, summaryQuery } from "./signup";

const VALUES = { name: "", city: "Pune", address: "", diet: "jain" as const, allergens: ["soy", "dairy"], budget: 350 };

describe("where a server error goes", () => {
  it.each([
    ["diet", 0], ["allergens", 0], ["city", 1], ["address", 1], ["name", 2], ["budget", 2], ["email", 3], ["password", 3],
  ])("%s is on step index %i", (field, step) => {
    expect(firstProblem([field])).toEqual({ step, field });
  });

  it("takes the earliest step when several fields are refused, and ignores unknown ones", () => {
    expect(firstProblem(["password", "budget", "nonsense"])).toEqual({ step: 2, field: "budget" });
    expect(firstProblem(["nonsense"])).toBeNull();
  });

  it("knows every field the server can name", () => {
    expect([...SIGNUP_FIELDS].sort()).toEqual(["address", "allergens", "budget", "city", "diet", "email", "name", "password"]);
  });
});

describe("what the count is asked for", () => {
  it("narrows only by what has been asked so far", () => {
    expect(summaryPath(summaryQuery(VALUES, 0))).toBe("/api/catalog/summary?diet=jain&allergens=dairy%2Csoy");
    expect(summaryPath(summaryQuery(VALUES, 1))).toBe("/api/catalog/summary?diet=jain&allergens=dairy%2Csoy&city=Pune");
    expect(summaryPath(summaryQuery(VALUES, 2))).toContain("&max_price=350");
  });

  it("leaves out an empty or impossible budget", () => {
    expect(summaryQuery({ ...VALUES, budget: Number.NaN }, 3).maxPrice).toBeUndefined();
    expect(summaryQuery({ ...VALUES, budget: 0 }, 3).maxPrice).toBeUndefined();
    expect(summaryQuery({ ...VALUES, budget: 9e9 }, 3).maxPrice).toBe(100000);
  });
});
