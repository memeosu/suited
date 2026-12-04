import { PlayingCard } from "@/components/Card";
import { Amount } from "@/components/table/Avatar";

interface Props {
  board: string[];
  pot: number | null;
  /** Replaces the pot line, for example once a hand is over. */
  note?: React.ReactNode;
  infoTestId?: string;
}

/** The middle of the table: five board slots and the pot. */
export default function TableCenter({ board, pot, note, infoTestId }: Props) {
  // Cards that arrive together (the flop) deal in one after another.
  const firstNew = board.length <= 3 ? 0 : board.length - 1;
  return (
    <section aria-label="Shared cards" className="center">
      <div className="board" data-testid="board">
        {[0, 1, 2, 3, 4].map((i) => {
          const card = board[i];
          return card ? (
            <PlayingCard key={card} card={card} size="sm" deal={Math.max(0, i - firstNew)} />
          ) : (
            <span key={i} className="pcard sm empty" aria-hidden="true" />
          );
        })}
      </div>
      <div className="pot" data-testid={infoTestId}>
        {note ?? (
          pot !== null && (
            <>
              <span className="label">Pot</span>
              <Amount value={pot} className="num" />
            </>
          )
        )}
      </div>
    </section>
  );
}
