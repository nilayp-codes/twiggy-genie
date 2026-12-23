import { AppHeader } from "@/components/AppHeader";
import { DemoBox } from "@/components/DemoBox";
import { HomeActions } from "@/components/HomeActions";
import { CheckIcon } from "@/components/icons";

const PROMISES = [
  ["Your diet and allergies are rules, not hints.", "Dishes you cannot eat are filtered out by the ordering system itself."],
  ["Nothing is ordered without your yes.", "You see items, total, delivery time and address first."],
  ["You can watch it work.", "Every search and cart change shows up as it happens."],
];

export default function Home() {
  return (
    <div className="flex min-h-dvh flex-col">
      <AppHeader />
      <main id="main" className="mx-auto grid w-full max-w-5xl flex-1 content-center items-center gap-8 px-4 py-8 md:grid-cols-2 md:gap-12">
        <section>
          <h1 className="text-3xl font-bold text-leaf-deep sm:text-4xl">
            Say what you&rsquo;re craving.
            <span className="mt-1 block text-ink">Genie does the rest.</span>
          </h1>
          <p className="mt-4 max-w-prose text-lg">
            An AI food-ordering assistant for six Indian cities. Ask in plain words, in English or Hinglish: it
            searches real menus, fills your cart and shows you the order before anything is placed.
          </p>
          <p className="mt-4 inline-block rounded-card rounded-bl-sm border border-line bg-card px-4 py-2 italic">
            &ldquo;Something spicy under ₹300, and no peanuts.&rdquo;
          </p>
          <ul className="mt-6 space-y-3">
            {PROMISES.map(([title, text]) => (
              <li key={title} className="flex gap-3">
                <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-turmeric">
                  <CheckIcon className="size-4" />
                </span>
                <span><strong>{title}</strong> <span className="text-muted">{text}</span></span>
              </li>
            ))}
          </ul>
          <HomeActions />
        </section>
        <DemoBox />
      </main>
    </div>
  );
}
