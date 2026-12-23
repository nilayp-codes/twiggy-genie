import { AppHeader } from "@/components/AppHeader";
import { DemoBox } from "@/components/DemoBox";
import { ExampleChat } from "@/components/home/ExampleChat";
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
      <main id="main" className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center px-4 py-4 md:py-8">
        {/* Phone: headline, demo, example, words. Wider: the example beside or under the headline,
            and "Try a demo" at the top of the last column. */}
        <div className="grid items-start gap-x-8 gap-y-4 md:grid-cols-2 md:grid-rows-[auto_auto_1fr] xl:grid-cols-3 xl:grid-rows-[auto_1fr]">
          <h1 className="text-xl font-bold text-balance text-leaf-deep sm:text-3xl md:col-start-1 md:row-start-1">
            Say what you&rsquo;re craving.
            <span className="block text-balance text-ink">Genie does the rest.</span>
          </h1>
          <div className="md:col-start-2 md:row-span-3 md:row-start-1 xl:col-start-3 xl:row-span-2">
            <DemoBox />
          </div>
          <div className="md:col-start-1 md:row-start-2 xl:col-start-2 xl:row-span-2 xl:row-start-1">
            <ExampleChat />
          </div>
          <section className="md:col-start-1 md:row-start-3 xl:row-start-2">
            <p className="max-w-prose">
              An AI food-ordering assistant for six Indian cities. Ask in plain words, in English or Hinglish: it
              searches real menus, fills your cart and shows you the order before anything is placed.
            </p>
            <ul className="mt-4 space-y-3">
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
        </div>
      </main>
    </div>
  );
}
