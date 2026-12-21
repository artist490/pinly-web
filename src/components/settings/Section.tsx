// Карточка настроек: заголовок, пояснение и содержимое. Вынесена из
// /settings/page.tsx, потому что её же рисует сезонный переключатель —
// секция «Оформление» целиком принадлежит ему и не должна появляться
// пустой карточкой вне новогоднего окна.

export function Section({
  title,
  description,
  icon,
  children,
}: {
  title: string;
  description?: string;
  icon?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-border-soft bg-surface-card p-5">
      <h2 className="flex items-center gap-2 text-lg font-bold">
        {icon}
        {title}
      </h2>
      {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}
