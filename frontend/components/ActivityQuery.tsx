"use client";

import { useSearchParams } from "next/navigation";
import { ActivityScreen } from "@/components/ActivityScreen";

export function ActivityQuery() {
  const id = useSearchParams().get("id") || "";
  return <ActivityScreen key={id} id={id} />;
}
