"use client";

import { useId, useState } from "react";
import "./training-fuel-ideas.css";

type DayKind = "everyday" | "run" | "long" | "strength" | "rest";
const IDEAS: Record<DayKind, { label: string; intro: string; meals: string[]; timing: string }> = {
  everyday: {
    label: "Everyday training", intro: "A flexible starting structure: regular meals with carbohydrate, protein, produce, and some fat.",
    meals: ["Breakfast: oats, yogurt or soy yogurt, and fruit.", "Lunch: rice or another grain, beans, tofu, chicken or fish, plus vegetables and a sauce you enjoy.", "Dinner: potatoes, pasta or rice with a protein source and vegetables.", "Optional snack: fruit with yogurt, toast with nut butter, or a small sandwich."],
    timing: "Adjust portions and snacks to appetite, your usual routine, and training. These are examples, not calorie or macro targets.",
  },
  run: {
    label: "Easy run day", intro: "Keep your usual meals. An easy run does not require a special diet.",
    meals: ["Before, if hungry: toast, a banana, or another familiar, easy-to-digest snack.", "After: your next regular meal, such as eggs or tofu with toast and fruit.", "Later meals: a grain or potato, a protein source, and vegetables."],
    timing: "Choose foods and timing that agree with your stomach. Water according to thirst is a starting point; heat and longer sessions change fluid needs.",
  },
  long: {
    label: "Long or demanding run", intro: "Make room for familiar carbohydrate-rich foods before training and a balanced meal afterward.",
    meals: ["Before: familiar oats, toast or a bagel with fruit; allow time to digest.", "During a long session: carry familiar fuel, such as a sports drink, gel or easy-to-eat food, and plan water access.", "After: rice, pasta or potatoes with eggs, tofu, beans, chicken or fish, plus fruit or vegetables.", "Later: a normal dinner and a snack if hungry."],
    timing: "Practice fueling in training, not for the first time on race day. Amounts depend on duration, conditions and tolerance; this panel does not calculate an individual fueling prescription.",
  },
  strength: {
    label: "Strength day", intro: "Keep carbohydrate for training energy and include a protein source across your usual meals.",
    meals: ["Breakfast: yogurt or soy yogurt with oats and berries, or eggs or tofu with toast.", "Lunch: a bean, chicken or tofu grain bowl with vegetables.", "Around training, if useful: fruit and yogurt, a sandwich, or your next regular meal.", "Dinner: fish, lentils or tofu with potatoes or rice and vegetables."],
    timing: "There is no need to rush a special shake. A regular meal or snack that fits your day is a practical option.",
  },
  rest: {
    label: "Rest day", intro: "Recovery still needs food. Keep regular meals instead of treating rest as a reason to skip them.",
    meals: ["Breakfast: a familiar meal with a protein source and carbohydrate.", "Lunch: a grain bowl, sandwich or soup with beans, tofu, eggs or another protein source.", "Dinner: a mix of carbohydrate, protein and vegetables that you enjoy.", "Snacks: follow hunger and your usual needs."],
    timing: "Appetite may differ from training days. Use it and your established routine rather than a rule to cut calories.",
  },
};

export function TrainingFuelIdeas({ defaultDay = "everyday" }: { defaultDay?: DayKind }) {
  const [day, setDay] = useState<DayKind>(defaultDay);
  const id = useId();
  const idea = IDEAS[day];
  return <section className="training-fuel-ideas" aria-label="Illustrative meal structures">
    <details>
      <summary>Meal ideas for training days</summary>
      <p className="hint">Illustrative ideas, not meals you logged or a personalized nutrition plan.</p>
      <label htmlFor={id}>Kind of day</label>
      <select id={id} value={day} onChange={event => setDay(event.target.value as DayKind)}>
        {Object.entries(IDEAS).map(([value, item]) => <option key={value} value={value}>{item.label}</option>)}
      </select>
      <p>{idea.intro}</p>
      <ul>{idea.meals.map(meal => <li key={meal}>{meal}</li>)}</ul>
      <p>{idea.timing}</p>
      <p className="hint">Swap foods for your preferences, allergies and restrictions. For medical dietary needs or a tailored fueling plan, use a qualified dietitian. These choices are not saved to your food log.</p>
    </details>
  </section>;
}
