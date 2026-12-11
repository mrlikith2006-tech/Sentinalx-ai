import { notFound } from "next/navigation";
import { allNavigationItems } from "@/components/navigation/navigation-config";
import { UnavailableFeature } from "@/components/navigation/unavailable-feature";

export default async function UnavailableFeaturePage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const route = allNavigationItems.find((item) => item.href.slice(1) === slug);
  if (!route) notFound();
  return <UnavailableFeature route={route} group={route.group} />;
}
