// Общий фолбэк для всех вложенных маршрутов. Раньше здесь был null: при
// переходе на медленную страницу человек видел пустоту и не понимал, грузится
// ли что-то. Теперь — скелетон сетки, повторяющий раскладку masonry, чтобы
// появление настоящих карточек не дёргало layout.
import { SkeletonGrid } from "@/components/ui/SkeletonGrid";

export default function Loading() {
  return (
    <div className="mx-auto w-full max-w-shell-wide px-4 py-6" aria-busy="true">
      <span className="sr-only" role="status">
        Загрузка…
      </span>
      <SkeletonGrid />
    </div>
  );
}
