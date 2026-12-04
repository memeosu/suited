/** Small line icons drawn at one stroke weight. Decorative unless a label is given. */
const PATHS = {
  chevron: "M9 6l6 6-6 6",
  back: "M15 6l-6 6 6 6",
  copy: "M9 9h10v10H9zM5 15V5h10",
  chat: "M5 5h14v10H10l-4 4v-4H5z",
  search: "M11 5a6 6 0 1 0 0 12a6 6 0 1 0 0-12zM20 20l-4.3-4.3",
  external: "M14 5h5v5M19 5l-8 8M17 14v5H5V7h5",
} as const;

export default function Icon({ name, size = 18 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className="icon"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
