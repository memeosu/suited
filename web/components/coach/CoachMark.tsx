import Icon from "@/components/Icon";

/** The coach's avatar: a speech mark on the one violet. Decoration only. */
export default function CoachMark({ size = "md" }: { size?: "sm" | "md" }) {
  return (
    <span className={`coachmark ${size}`} aria-hidden="true">
      <Icon name="chat" size={size === "sm" ? 14 : 18} />
    </span>
  );
}
