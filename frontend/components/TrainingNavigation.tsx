"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function TrainingNavigation() {
  const recovery = (usePathname() || "").replace(/\/$/, "") === "/recovery";
  return <nav className="training-navigation" aria-label="Training views">
    <Link href="/activities" aria-current={!recovery ? "page" : undefined}>Activity log</Link>
    <Link href="/recovery" aria-current={recovery ? "page" : undefined}>Recovery</Link>
  </nav>;
}
