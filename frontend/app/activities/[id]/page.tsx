import { ActivityScreen } from "@/components/ActivityScreen";
import sampleDetails from "@/data/activity-details.json";

export function generateStaticParams() {
  return Object.keys(sampleDetails).map((id) => ({ id }));
}

export default async function ActivityPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ActivityScreen id={id} />;
}
