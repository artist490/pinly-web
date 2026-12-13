import { Suspense } from "react";
import { connection } from "next/server";
import { AdminUserDetail } from "./AdminUserDetail";

type Props = { params: Promise<{ id: string }> };

// Карточка пользователя тянет данные из базы на каждый запрос: пререндерить
// её нечем. Тот же приём, что у /pin/[id]: динамический доступ внутри Suspense.
export const instant = false;

async function Content({ params }: Props) {
  await connection();
  const { id } = await params;
  return <AdminUserDetail id={id} />;
}

export default function AdminUserDetailPage({ params }: Props) {
  return (
    <Suspense fallback={null}>
      <Content params={params} />
    </Suspense>
  );
}
