import { Suspense } from "react";
import { ActivityQuery } from "@/components/ActivityQuery";

export default function ActivityPage() {
  return <Suspense fallback={null}><ActivityQuery /></Suspense>;
}
