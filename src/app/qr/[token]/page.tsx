import { Suspense } from "react";
import { QrApprove } from "./QrApprove";

// Токен приходит из адреса, а шапка и подвал читают путь через usePathname —
// статическую оболочку тут не собрать. Тот же приём, что у /pin/[id]:
// сегмент объявляется блокирующим, а клиентская часть живёт под Suspense.
export const instant = false;

export default function QrApprovePage() {
  return (
    <Suspense fallback={<p className="py-20 text-center text-sm text-muted">Загрузка…</p>}>
      <QrApprove />
    </Suspense>
  );
}
