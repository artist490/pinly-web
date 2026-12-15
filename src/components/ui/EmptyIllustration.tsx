// Объёмные иллюстрации пустых состояний из public/illustrations.
// Картинка декоративная: смысл рядом несут заголовок и текст, поэтому
// alt пустой и aria-hidden. Размеры подобраны под пустые экраны: на
// мобильном меньше, на десктопе чуть крупнее.

type IllustrationName = "board" | "box" | "search" | "chat";
type Size = "sm" | "md" | "lg";

const SIZES: Record<Size, string> = {
  sm: "h-24 w-24",
  md: "h-36 w-36 sm:h-40 sm:w-40",
  lg: "h-40 w-40 sm:h-48 sm:w-48",
};

export function EmptyIllustration({
  name,
  size = "md",
  className = "",
}: {
  name: IllustrationName;
  size?: Size;
  className?: string;
}) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- статичный PNG из public, без оптимизатора
    <img
      src={`/illustrations/${name}.png`}
      alt=""
      aria-hidden="true"
      draggable={false}
      loading="lazy"
      className={`mx-auto object-contain ${SIZES[size]} ${className}`}
    />
  );
}
