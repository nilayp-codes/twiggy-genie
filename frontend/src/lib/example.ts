// The sample exchange on the landing page. The dish is real (a test checks it against the dataset):
// what the ordering system finds in Bengaluru for a vegetarian with a peanut allergy.

export const EXAMPLE = {
  ask: "Something spicy under ₹300, and no peanuts.",
  answer: "Mysore Masala Dosa from Sweet Corner 85: spice 4 of 5, no peanuts.",
  dishId: "D2114",
  dish: "Mysore Masala Dosa (Regular)",
  restaurant: "Sweet Corner 85",
  price: 272,
  minutes: 24, // from the city centre, where the example delivers
};

const PAUSE = 14; // ticks between the question and the answer
export const TICK_MS = 25;
export const DONE_AT = EXAMPLE.ask.length + PAUSE + EXAMPLE.answer.length + 6;

/** How much of each part is on screen after `ticks`: one letter a tick, then the card. */
export function exampleAt(ticks: number) {
  return {
    ask: Math.min(EXAMPLE.ask.length, ticks),
    answer: Math.max(0, Math.min(EXAMPLE.answer.length, ticks - EXAMPLE.ask.length - PAUSE)),
    card: ticks >= DONE_AT,
  };
}
