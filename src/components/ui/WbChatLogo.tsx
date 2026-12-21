export function WbChatLogo({
  size = 24,
  className = "",
}: {
  size?: number;
  className?: string;
}) {
  return (
    <img
      src="/brand/wb-chat.svg"
      alt=""
      width={size}
      height={size}
      aria-hidden="true"
      draggable={false}
      className={className}
    />
  );
}
