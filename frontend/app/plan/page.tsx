"use client";

import { useState } from "react";
import { Shell } from "@/components/Shell";
import { usePlanPreview } from "@/components/DailyCoach";
import { PlanEditor } from "@/components/PlanEditor";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import type { PlanResponse } from "@/lib/types";

export default function PlanPage() {
  const [weekOffset,setWeekOffset] = useState(0);
  const { data, source } = useLab<PlanResponse>(`/plan?week_offset=${weekOffset}`, catalog.plan);
  const { review, draftDays } = usePlanPreview(data, weekOffset, source === "api");
  return <Shell meta={data.meta} source={source}>{review}<PlanEditor draftDays={draftDays} data={data} source={source} weekOffset={weekOffset} onWeekChange={setWeekOffset} /></Shell>;
}
