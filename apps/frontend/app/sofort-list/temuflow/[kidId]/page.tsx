import Link from "next/link";
import { notFound } from "next/navigation";
import { TemuflowProduct } from "../../../../components/inventory/sofort-list/temuflow-product";
import { AppShell } from "../../../../components/layout/app-shell";

export default async function TemuflowPage({ params }: { params: Promise<{ kidId: string }> }) {
  const { kidId } = await params;
  const parsed = Number(kidId);
  if (!/^[1-9]\d*$/.test(kidId) || !Number.isSafeInteger(parsed)) notFound();
  return (
    <AppShell titleKey="navSofortList" subtitleKey="sofortListSubtitle">
      <header className="mx-auto mb-4 max-w-3xl">
        <Link href="/sofort-list" className="underline">Back to Sofort list</Link>
        <h1 className="mt-2 font-semibold">TEMUFLOW · kid_id {parsed}</h1>
      </header>
      <TemuflowProduct key={parsed} kidId={parsed} />
    </AppShell>
  );
}
