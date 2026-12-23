// Four starter messages. The two dish names per city and diet exist in the dataset, so a suggestion
// never leads to "there is none here".

import type { Diet } from "./types";

type Pair = [string, string];

const LOCAL: Record<string, Record<Diet, Pair>> = {
  Bengaluru: {
    veg: ["a masala dosa", "something with paneer"], jain: ["idli sambar", "rasmalai"],
    eggetarian: ["a masala dosa", "a chocolate brownie"], nonveg: ["a chicken kathi roll", "a masala dosa"],
  },
  Chennai: {
    veg: ["a masala dosa", "a veg dum biryani"], jain: ["idli sambar", "lemon rice"],
    eggetarian: ["an egg biryani", "a masala dosa"], nonveg: ["a chicken biryani", "a masala dosa"],
  },
  Delhi: {
    veg: ["veg hakka noodles", "pav bhaji"], jain: ["paneer butter masala", "rasmalai"],
    eggetarian: ["egg fried rice", "pav bhaji"], nonveg: ["a chicken kathi roll", "egg fried rice"],
  },
  Hyderabad: {
    veg: ["a veg dum biryani", "a masala dosa"], jain: ["idli sambar", "millet khichdi"],
    eggetarian: ["an egg biryani", "a masala dosa"], nonveg: ["a chicken biryani", "a masala dosa"],
  },
  Mumbai: {
    veg: ["sprouts chaat", "a veg dum biryani"], jain: ["idli sambar", "a quinoa salad"],
    eggetarian: ["an egg biryani", "sprouts chaat"], nonveg: ["a chicken biryani", "a grilled chicken bowl"],
  },
  Pune: {
    veg: ["vada pav", "veg manchurian"], jain: ["paneer butter masala", "rasmalai"],
    eggetarian: ["egg fried rice", "vada pav"], nonveg: ["butter chicken", "egg fried rice"],
  },
};

export function suggestions(city: string, diet: Diet): string[] {
  const [first, second] = LOCAL[city]?.[diet] ?? ["something spicy", "something sweet"];
  return [
    `Order me ${first} under ₹300`,
    `I'm craving ${second}`,
    "Something spicy that arrives in 35 minutes",
    "What's good for dinner under ₹250?",
  ];
}
