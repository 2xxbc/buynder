// The small lime number in the menus. `what` is read out after the number ("2 friend requests waiting").
export default function CountBadge({ count, what, className = '', testid }) {
  if (!count) return null
  return (
    <span className={`inline-flex min-w-5 h-5 px-1.5 items-center justify-center rounded-full bg-volt text-stage text-xs font-bold tabular-nums ${className}`} data-testid={testid}>
      {count}<span className="sr-only"> {what}</span>
    </span>
  )
}
